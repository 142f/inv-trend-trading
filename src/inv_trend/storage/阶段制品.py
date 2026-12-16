"""阶段结果的确定性序列化与统一仓库发布。"""
from __future__ import annotations

import json

from .基础 import digest, encoded
from .仓库 import open_storage
from .帧编解码 import _scalar, decode_frame, encode_frame  # noqa: F401  (兼容旧导入路径)


class StageStore:
    def __init__(self, root='.'):
        self.storage = open_storage(root)

    def publish(self, stage, body, *, parameters=None):
        parameters = parameters or {}
        identity = digest({'stage': stage, 'body': body, 'parameters': parameters})
        self.storage.publish(stage, identity, 'stage', {'阶段结果.json': encoded(body)}, config=parameters)
        return identity

    def load(self, identity):
        manifest = self.storage.manifest(identity)
        item = next(item for item in manifest['files'] if item['logical_name'] == '阶段结果.json')
        self.storage._verify_manifest(manifest)
        return manifest, json.loads(self.storage._path(item['path']).read_bytes())
