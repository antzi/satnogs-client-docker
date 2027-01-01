"""Optional, local fail-closed authorization for observation-scoped IQ capture.

The host supplies a read-only, boot-bound policy; this module never contacts
any network service or embeds project identity/credentials.
"""
import json
import math
import os
import re
import stat
import time
from pathlib import Path

MIB = 1024 * 1024
MAX_POLICY_BYTES = 65536
MAX_GRANTS = 128
POLICY_TTL_S = 180
START_TOLERANCE_S = 120
MAX_DURATION_S = 1200
MAX_RATE = 500000
MAX_BYTES = 2 * 1024**3
BARES_RESERVE_MIB = 4096
POLICY_ENV = 'BARES_CAPTURE_POLICY_PATH'
ENABLE_ENV = 'BARES_CAPTURE_POLICY_ENABLED'
DEFAULT_POLICY = '/etc/bares-selected/capture-policy.json'
SUPPORTED = {
    'satnogs_fm.py', 'satnogs_fsk.py', 'satnogs_fsk_ax25.py',
    'satnogs_fsk_ax100_mode5.py', 'satnogs_fsk_ax100_mode6.py',
    'satnogs_sstv_pd120_demod.py', 'satnogs_lrpt.py',
}


def policy_enabled():
    value = os.getenv(ENABLE_ENV, 'true').strip().lower()
    if value in ('true', 'yes', '1'):
        return True
    if value in ('false', 'no', '0'):
        return False
    raise ValueError(f'Invalid {ENABLE_ENV}')


def _unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('Duplicate policy key')
        obj[key] = value
    return obj


def load_policy(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise ValueError('Policy is not a regular file')
        raw = file.read(MAX_POLICY_BYTES + 1)
    if len(raw) > MAX_POLICY_BYTES:
        raise ValueError('Capture policy too large')
    return json.loads(raw, object_pairs_hook=_unique_pairs)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def authorized_grant(policy, station_id, observation_id, observation_end,
                     boot_id, now_boot, now_wall):
    """Validate the existing schema, time and identity without side effects."""
    if type(station_id) is not int or station_id <= 0:
        raise ValueError('Invalid local station identity')
    if not isinstance(policy, dict) or any(type(policy.get(key)) is not int for key in (
        'schema_version', 'station_id', 'policy_ttl_s', 'start_tolerance_s'
    )) or (
        policy['schema_version'] != 1 or policy['station_id'] != station_id
        or policy['policy_ttl_s'] != POLICY_TTL_S
        or policy['start_tolerance_s'] != START_TOLERANCE_S
    ):
        raise ValueError('Invalid capture policy identity')
    if not isinstance(boot_id, str) or not boot_id or policy.get('boot_id') != boot_id:
        raise ValueError('Capture policy from previous boot')
    fetched, expires = policy.get('fetched_boottime'), policy.get('valid_until_boottime')
    if not all(_number(v) for v in (fetched, expires, now_boot, now_wall)):
        raise ValueError('Invalid policy timestamp')
    if expires - fetched != POLICY_TTL_S or not 0 <= fetched <= now_boot < expires:
        raise ValueError('Capture policy expired')
    server_time = policy.get('server_time')
    if type(server_time) is not int or server_time <= 0:
        raise ValueError('Invalid server timestamp')
    age = now_boot - fetched
    estimated_now = server_time + age
    if abs(now_wall - estimated_now) > 60:
        raise ValueError('System clock changed')
    observations = policy.get('observations')
    if not isinstance(observations, dict) or len(observations) > MAX_GRANTS:
        raise ValueError('Invalid capture grants')
    if not re.fullmatch(r'[1-9][0-9]{0,18}', observation_id):
        raise ValueError('Invalid observation identity')
    grant = observations.get(observation_id)
    if not isinstance(grant, dict) or set(grant) != {'starts_at', 'ends_at', 'sample_rate'} or not all(type(v) is int for v in grant.values()):
        raise ValueError('Observation not authorized or invalid grant')
    start, end, rate = grant['starts_at'], grant['ends_at'], grant['sample_rate']
    if not 0 < start < end or not 0 < end - start <= MAX_DURATION_S:
        raise ValueError('Invalid authorized capture interval')
    if not 1 <= rate <= MAX_RATE or (end - start) * rate * 4 > MAX_BYTES:
        raise ValueError('Invalid authorized sample rate or size')
    earliest_now, latest_now = server_time + max(0, age - 30), estimated_now + 1
    if earliest_now < start - START_TOLERANCE_S or latest_now > start + START_TOLERANCE_S or latest_now >= end:
        raise ValueError('Outside authorized capture window')
    if not _number(observation_end) or abs(observation_end - end) > 2:
        raise ValueError('Observation end time changed')
    return grant


def _available(path):
    f = os.statvfs(path)
    return f.f_bavail * f.f_frsize


def reserve_bytes():
    generic = int(os.getenv('IQ_MIN_FREE_MIB', '1024'))
    if generic < 1:
        raise ValueError('Invalid IQ_MIN_FREE_MIB')
    return max(BARES_RESERVE_MIB, generic) * MIB


def configure_capture(flowgraph, station_id, observation_id, observation_end,
                      script_name, actual_rate, iq_prefix, local_iq_enabled,
                      logger):
    """Gate the new dispatcher IQ subscriber before the receiver starts.

    Disabled policy restores the generic path untouched; enabled but any error
    disables IQ only, never the main receiver/audio/frame processing.
    """
    try:
        enabled = policy_enabled()
    except (ValueError, OSError):
        enabled = True  # invalid configuration must never bypass authorization
    if not enabled:
        return None
    params = flowgraph.parameters
    params['enable-iq-dump'] = '0'
    params.pop('iq-file-no-suffix', None)
    try:
        if not policy_enabled():
            raise ValueError('Capture policy configuration changed')
        if local_iq_enabled is not True:
            raise ValueError('Local IQ capture disabled')
        if flowgraph.script != 'flowgraph_dispatcher' or script_name not in SUPPORTED:
            raise ValueError('Unsupported capture flowgraph')
        oid = str(observation_id)
        if not re.fullmatch(r'[1-9][0-9]{0,18}', oid):
            raise ValueError('Invalid observation identity')
        if observation_end.tzinfo is None or observation_end.utcoffset() is None:
            raise ValueError('Observation end time must be timezone aware')
        end = observation_end.timestamp()
        boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        now_boot, now_wall = time.clock_gettime(time.CLOCK_BOOTTIME), time.time()
        grant = authorized_grant(load_policy(os.getenv(POLICY_ENV, DEFAULT_POLICY)),
                                  station_id, oid, end, boot_id, now_boot, now_wall)
        if type(actual_rate) is not int or actual_rate != grant['sample_rate']:
            raise ValueError('Authorized sample rate mismatch')
        if script_name == 'satnogs_sstv_pd120_demod.py' and actual_rate != 66560:
            raise ValueError('Unsupported SSTV IQ rate')
        if script_name == 'satnogs_lrpt.py' and actual_rate not in (288000, 320000):
            raise ValueError('Unsupported LRPT IQ rate')
        remaining = end - now_wall
        if not 0 < remaining <= MAX_DURATION_S:
            raise ValueError('Invalid remaining duration')
        size = math.ceil((remaining + 5) * actual_rate * 4)
        if size > MAX_BYTES:
            raise ValueError('Estimated IQ file too large')
        if not isinstance(iq_prefix, str) or not os.path.isabs(iq_prefix):
            raise ValueError('IQ_DUMP_FILENAME must be an absolute prefix')
        prefix = Path(iq_prefix)
        if not prefix.name or prefix.suffix in ('.raw', '.zst') or prefix.parent.resolve() != prefix.parent:
            raise ValueError('Invalid or symlinked IQ directory/prefix')
        stem = Path(f'{prefix}_{oid}_{actual_rate}')
        if any(os.path.lexists(str(stem) + suffix) for suffix in ('', '.raw', '.raw.zst')):
            raise ValueError('IQ file already exists')
        if _available(prefix.parent) - size < reserve_bytes():
            raise ValueError('Insufficient disk reserve')
        # The independent ZMQ recorder appends `.raw` exactly once.
        params['iq-file-path'] = str(stem)
        params['iq-file-no-suffix'] = True
        params['enable-iq-dump'] = '1'
        logger.info('BARES IQ enabled: observation %s, %s sps', oid, actual_rate)
        return True
    except (OSError, ValueError, TypeError, AttributeError, OverflowError) as error:
        params['enable-iq-dump'] = '0'
        params.pop('iq-file-no-suffix', None)
        logger.warning('BARES IQ disabled for %s: %s', observation_id, error)
        return False
