"""兼容别名：界址查复函操作层（letter_dispatch），实现位于 :mod:`domain.letters`。

同批任务的新功能常拆成 ``<名册模块>`` + ``<名册>_dispatch`` 两个模块；
本模块把 ``domain.letters`` 的全部处理器与函数别名原样转出。
"""
from domain.letters import *  # noqa: F401,F403
from domain import letters as _implementation  # noqa: F401

install = _implementation.install
ensure_world = _implementation.ensure_world
issue = _implementation.issue
issue_letter = _implementation.issue_letter
create_letter = _implementation.create_letter
sign_letter = _implementation.sign_letter
open_letter = _implementation.open_letter
reply_grid = _implementation.reply_grid
grid_reply = _implementation.grid_reply
preview = _implementation.preview
inspect = _implementation.inspect
inspect_letter = _implementation.inspect_letter
get_letter = _implementation.get_letter
list_letters = _implementation.list_letters
map_lookup = _implementation.map_lookup
check_map = _implementation.check_map
arbitrate = _implementation.arbitrate
record_ruling = _implementation.record_ruling
adjudicate = _implementation.adjudicate
build_letter = _implementation.build_letter
normalize_grid = _implementation.normalize_grid
normalize_disposition = _implementation.normalize_disposition
normalize_ruling_choice = _implementation.normalize_ruling_choice
