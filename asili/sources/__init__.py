"""Upstream data sources, one module each.

Every module here exposes the same shape so that mirroring is uniform:

    LICENCE          what the upstream data is licensed under
    REDISTRIBUTABLE  whether a dataset release may bundle it

The packager refuses to include anything whose REDISTRIBUTABLE is False, so
the licence is a property of the code rather than a note in a wiki nobody
reads. See docs/04-data.md.
"""
