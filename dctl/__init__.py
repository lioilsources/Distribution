"""Subcommand modules of bin/distctl (split to keep bin/distctl short).

Each module exposes register(sub, core): `sub` is the argparse subparsers object,
`core` a namespace with bin/distctl's helpers (load_registry, find_app, Fail, ...).
"""
