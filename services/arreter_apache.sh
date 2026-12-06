#!/usr/bin/env bash
apache2 -d /tmp/mp2_apache -f /tmp/mp2_apache/apache.conf -k stop 2>/dev/null || true
