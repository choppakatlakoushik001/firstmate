"""Tiny fixture for real Archify render test."""


def greet(names):
    out = []
    for name in names:
        if name:
            out.append(name.upper())
    return out
