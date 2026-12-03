"""Fixture beta calling alpha."""

from alpha import Processor


def orchestrate(items):
    proc = Processor()
    if items:
        return proc.run_all(items, "fast")
    return 0
