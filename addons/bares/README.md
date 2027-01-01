# Optional BARES capture-policy overlay

This dedicated image layer is separate from the generic SatNOGS client and
its local IQ disk-space guard. It restricts IQ capture to an authorized,
observation-specific grant supplied as a local, read-only policy file. It
never contacts any remote service and contains no station identity, server
endpoint, credentials or fixed observation IDs. The trusted host-side
policy refresher and IQ upload service remain separate operational tools.

## Build and configuration

Use an already validated combined SatNOGS image containing the standalone
ZMQ IQ subscriber and generic `iq_space_guard.py`, identified by an immutable
manifest digest. The image layer does not rebuild or redistribute SDKs on
its own; only use a base image you are allowed to redistribute.

```sh
docker buildx build --platform linux/arm64 --load \
  --build-arg BASE_IMAGE='<validated combined image>@sha256:<digest>' \
  -f addons/Dockerfile.bares -t satnogs-client:bares-test addons
```

The BARES image defaults to `BARES_CAPTURE_POLICY_ENABLED=true`, local
`IQ_MIN_FREE_MIB=4096`. Set a positive `SATNOGS_STATION_ID` as in a normal
client. The station operator must separately opt into local recording with
`ENABLE_IQ_DUMP=True` and set `IQ_DUMP_FILENAME` to an absolute prefix on
the desired mounted disk. The BARES layer cannot override a local opt-out.
Mount the trusted host policy directory read-only at `/etc/bares-selected`
(or configure `BARES_CAPTURE_POLICY_PATH` to an equivalent read-only file).
An absent, malformed, stale, wrong-station or wrong-boot policy disables IQ
only; the receiver, audio, decoder, tracking and scheduler are unchanged.
Explicit `BARES_CAPTURE_POLICY_ENABLED=false` leaves generic local capture
behavior untouched. Do not use a raw-protected upload workflow with
optional IQ compression enabled; its host uploader should validate the
actual file length/completeness before upload, not assume a grant proves
complete capture.

The existing host policy schema is version 1. Its identity is `station_id`;
`boot_id` is the current host kernel boot ID. `fetched_boottime` and
`valid_until_boottime` are monotonic CLOCK_BOOTTIME seconds, 180 seconds
apart; `server_time` is the server Unix timestamp at fetch, and
`start_tolerance_s` is 120 seconds. Values are verified against the current
boot and wall clock. `observations` maps decimal observation IDs to a record
containing only `starts_at`, `ends_at` (Unix seconds), and `sample_rate`
(complex samples/second). The policy file must be regular and bounded; the
host is trusted to refresh it and keep the mounting directory read-only.
This local freshness/identity validation is not a cryptographic signature
or a replacement for authorization at the host-side service.

The supported new-client dispatcher capture routes are FM, documented FSK
scripts, SSTV at 66,560 sps, and LRPT at 288,000 or 320,000 sps. The actual
client sample-rate helper must match the grant. Grant intervals cannot
exceed 20 minutes or 2 GiB of interleaved ci16 IQ and the local preflight
reserves at least 4 GiB plus the estimated recording. The generic disk guard
still checks each IQ write and stops the independent subscriber at its
configured free-space reserve, retaining complete packets; the BARES image
uses the stronger 4 GiB default. The BARES layer adds exclusive file creation
only in its image, so a race cannot overwrite an existing capture. The
observer supplies `<prefix>_<observation-id>_<sample-rate>` and the new
subscriber appends `.raw` exactly once.

Old clients that write directly inside their receiver graph are **not**
compatible with this new dispatcher overlay. They retain their existing
operator-managed BARES policy binds until a separate migration verifies
receiver, path, rate, policy, upload and disk behavior. Do not mount an old
Python client observer over the new pipx client.

## Tests

```sh
python3 -m unittest discover -s addons/tests -p test_bares_capture_policy.py
SATNOGS_BASE_FIXTURE=/path/to/unpatched/base-fixture \
  python3 -m unittest discover -s addons/tests -p test_bares_capture_policy.py
```

The second command also applies the exact combined generic patches, installs
the BARES layer and tests the exclusive-open adaptation; the generic write,
stop and compression functions are verified unchanged. A real receiver,
station-side grant refresher, uploader and remote integration remain separate
acceptance steps. No received recordings or private configuration are needed.
