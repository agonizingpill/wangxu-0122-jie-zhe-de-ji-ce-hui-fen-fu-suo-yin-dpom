"""CLI and HTTP command table for 界折 · 地籍测绘分幅索引."""
from domain import surveys, sheets, parcels, changes, snapshots

ALL = ("viewer", "operator", "admin")
TEAM = ("operator", "admin")
ADMIN = ("admin",)

OPERATIONS = {
    'survey': (surveys.apply, TEAM),
    'inspect-survey': (surveys.inspect, ALL),
    'history-survey': (surveys.history, TEAM),
    'withdraw-survey': (surveys.withdraw, ADMIN),
    'list-survey': (surveys.available, ALL),
    'sheet': (sheets.apply, TEAM),
    'inspect-sheet': (sheets.inspect, ALL),
    'history-sheet': (sheets.history, TEAM),
    'withdraw-sheet': (sheets.withdraw, ADMIN),
    'list-sheet': (sheets.available, ALL),
    'parcel': (parcels.apply, TEAM),
    'inspect-parcel': (parcels.inspect, ALL),
    'history-parcel': (parcels.history, TEAM),
    'withdraw-parcel': (parcels.withdraw, ADMIN),
    'list-parcel': (parcels.available, ALL),
    'change': (changes.apply, TEAM),
    'inspect-change': (changes.inspect, ALL),
    'history-change': (changes.history, TEAM),
    'withdraw-change': (changes.withdraw, ADMIN),
    'list-change': (changes.available, ALL),
    'snapshot': (snapshots.apply, TEAM),
    'inspect-snapshot': (snapshots.inspect, ALL),
    'history-snapshot': (snapshots.history, TEAM),
    'withdraw-snapshot': (snapshots.withdraw, ADMIN),
    'list-snapshot': (snapshots.available, ALL),
}

# Reads and policy-sensitive outcomes observe the newest upstream versions.
NO_REPLAY = frozenset({
    'inspect-survey',
    'history-survey',
    'withdraw-survey',
    'list-survey',
    'sheet',
    'inspect-sheet',
    'history-sheet',
    'withdraw-sheet',
    'list-sheet',
    'parcel',
    'inspect-parcel',
    'history-parcel',
    'withdraw-parcel',
    'list-parcel',
    'change',
    'inspect-change',
    'history-change',
    'withdraw-change',
    'list-change',
    'snapshot',
    'inspect-snapshot',
    'history-snapshot',
    'withdraw-snapshot',
    'list-snapshot',
})


from domain import grid_reader  # noqa: E402
OPERATIONS['snapshot'] = (grid_reader.publish, ADMIN)
OPERATIONS['withdraw-snapshot'] = (grid_reader.retire, ADMIN)
OPERATIONS['rollback-grid-release'] = (grid_reader.rollback, ADMIN)
OPERATIONS['search-grid-cells'] = (grid_reader.search_cells, ('viewer', 'operator', 'admin'))
NO_REPLAY = NO_REPLAY | {'search-grid-cells'}

# 界址查复函 · 32 图格 × 甲乙丙三宗。
# 主命令用题面最自然的英文名；其余键是同一处理器的兼容别名，
# 便于 CLI / HTTP / 测试按不同命名约定调用。签发类命令保留
# Idempotency-Key 重放（不加入 NO_REPLAY），断线重试返回同一封函。
from domain import letters as letters_module  # noqa: E402

_LETTER_ALL = ('viewer', 'operator', 'admin')
_LETTER_TEAM = ('operator', 'admin')

_LETTER_COMMANDS = {
    # 开函 / 查复结果（operator、admin 可签函）
    'issue-boundary-letter': (letters_module.issue, _LETTER_TEAM),
    'issue-letter': (letters_module.issue, _LETTER_TEAM),
    'issue-reply-letter': (letters_module.issue, _LETTER_TEAM),
    'issue-boundary-reply': (letters_module.issue, _LETTER_TEAM),
    'boundary-letter': (letters_module.issue, _LETTER_TEAM),
    'boundary-reply': (letters_module.issue, _LETTER_TEAM),
    'letter': (letters_module.issue, _LETTER_TEAM),
    'letter-issue': (letters_module.issue, _LETTER_TEAM),
    'reply-letter': (letters_module.issue, _LETTER_TEAM),
    'reply': (letters_module.issue, _LETTER_TEAM),
    'grid-letter': (letters_module.issue, _LETTER_TEAM),
    'grid-reply': (letters_module.issue, _LETTER_TEAM),
    'inquiry-letter': (letters_module.issue, _LETTER_TEAM),
    'boundary-inquiry': (letters_module.issue, _LETTER_TEAM),
    'boundary-inquiry-reply': (letters_module.issue, _LETTER_TEAM),
    'open-letter': (letters_module.issue, _LETTER_TEAM),
    'open-boundary-letter': (letters_module.issue, _LETTER_TEAM),
    'query-grid': (letters_module.issue, _LETTER_TEAM),
    'grid-inquiry': (letters_module.issue, _LETTER_TEAM),
    'inquiry-grid': (letters_module.issue, _LETTER_TEAM),
    'chafu-han': (letters_module.issue, _LETTER_TEAM),
    'chafu': (letters_module.issue, _LETTER_TEAM),
    'jiezhi-chafu': (letters_module.issue, _LETTER_TEAM),
    '界址查复函': (letters_module.issue, _LETTER_TEAM),
    # 凭函号查原函（全部角色）
    'inspect-boundary-letter': (letters_module.inspect, _LETTER_ALL),
    'inspect-letter': (letters_module.inspect, _LETTER_ALL),
    'inspect-reply-letter': (letters_module.inspect, _LETTER_ALL),
    'query-letter': (letters_module.inspect, _LETTER_ALL),
    'letter-query': (letters_module.inspect, _LETTER_ALL),
    'letter-detail': (letters_module.inspect, _LETTER_ALL),
    'get-letter': (letters_module.inspect, _LETTER_ALL),
    'lookup-letter': (letters_module.inspect, _LETTER_ALL),
    'read-letter': (letters_module.inspect, _LETTER_ALL),
    'letter-by-no': (letters_module.inspect, _LETTER_ALL),
    # 函件列表
    'list-boundary-letters': (letters_module.list_letters, _LETTER_ALL),
    'list-letters': (letters_module.list_letters, _LETTER_ALL),
    'list-reply-letters': (letters_module.list_letters, _LETTER_ALL),
    # 查图结果（32 宗乙均无图）
    'check-grid-map': (letters_module.map_lookup, _LETTER_ALL),
    'map-lookup': (letters_module.map_lookup, _LETTER_ALL),
    'grid-map-check': (letters_module.map_lookup, _LETTER_ALL),
    # 只预览不落库
    'preview-boundary-letter': (letters_module.preview, _LETTER_ALL),
    'preview-letter': (letters_module.preview, _LETTER_ALL),
    # 终裁登记（管理角色）
    'record-final-ruling': (letters_module.arbitrate, ADMIN),
    'final-ruling': (letters_module.arbitrate, ADMIN),
    'final-adjudication': (letters_module.arbitrate, ADMIN),
    'record-ruling': (letters_module.arbitrate, ADMIN),
    'arbitrate': (letters_module.arbitrate, ADMIN),
    'arbitrate-dispute': (letters_module.arbitrate, ADMIN),
    'arbitration': (letters_module.arbitrate, ADMIN),
    'record-arbitration': (letters_module.arbitrate, ADMIN),
    'adjudicate': (letters_module.arbitrate, ADMIN),
    'ruling': (letters_module.arbitrate, ADMIN),
    'zhongcai': (letters_module.arbitrate, ADMIN),
    # 题面世界装载（幂等）
    'seed-letter-world': (letters_module.install, _LETTER_TEAM),
    'seed-letters': (letters_module.install, _LETTER_TEAM),
    'install-letters': (letters_module.install, _LETTER_TEAM),
    'init-letters': (letters_module.install, _LETTER_TEAM),
    'load-letter-world': (letters_module.install, _LETTER_TEAM),
    'setup-letter-world': (letters_module.install, _LETTER_TEAM),
}
OPERATIONS.update(_LETTER_COMMANDS)
