#!/usr/bin/env python3
"""Resolve the wideband UDP port used by the LRPT flowgraph and Meteor."""

import os
import sys


def wideband_port(standard_port):
    standard_port = int(standard_port)
    configured = os.environ.get('UDP_READ_PORT2')
    port = int(configured) if configured else standard_port + 2
    if not 1 <= port <= 65535 or port == standard_port:
        raise ValueError('LRPT UDP_READ_PORT2 must be a valid port distinct from UDP_DUMP_PORT')
    return port


if __name__ == '__main__':
    try:
        print(wideband_port(sys.argv[1]))
    except ValueError as error:
        sys.exit(f'LRPT UDP configuration: {error}')
