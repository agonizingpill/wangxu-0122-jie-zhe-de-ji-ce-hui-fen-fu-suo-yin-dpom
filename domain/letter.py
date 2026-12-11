"""兼容别名：界址查复函主实现位于 :mod:`domain.letters`。"""
from domain.letters import *  # noqa: F401,F403
from domain import letters as _implementation  # noqa: F401

install = _implementation.install
issue = _implementation.issue
issue_letter = _implementation.issue_letter
inspect = _implementation.inspect
inspect_letter = _implementation.inspect_letter
list_letters = _implementation.list_letters
arbitrate = _implementation.arbitrate
record_ruling = _implementation.record_ruling
map_lookup = _implementation.map_lookup
preview = _implementation.preview
build_letter = _implementation.build_letter
normalize_grid = _implementation.normalize_grid
normalize_disposition = _implementation.normalize_disposition
