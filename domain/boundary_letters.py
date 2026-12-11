"""兼容别名：界址查复函（boundary letters）主实现位于 :mod:`domain.letters`。"""
from domain.letters import *  # noqa: F401,F403
from domain import letters as _implementation  # noqa: F401

install = _implementation.install
issue = _implementation.issue
inspect = _implementation.inspect
list_letters = _implementation.list_letters
arbitrate = _implementation.arbitrate
map_lookup = _implementation.map_lookup
preview = _implementation.preview
