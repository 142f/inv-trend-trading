"""帧的确定性序列化/反序列化（纯函数，无仓储依赖）。

独立成叶子模块，使 研究结果_v3 只依赖编解码本身，而不依赖 阶段制品 里的
StageStore（后者依赖 仓库，会构成 storage 包内的环）。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _scalar(value):
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return pd.Timestamp(value).isoformat()
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def encode_frame(frame):
    return {
        'columns': list(frame.columns),
        'dtypes': [str(dtype) for dtype in frame.dtypes],
        'index': [_scalar(value) for value in frame.index],
        'index_kind': 'datetime' if isinstance(frame.index, pd.DatetimeIndex) else 'index',
        'index_dtype': str(frame.index.dtype),
        'index_name': frame.index.name,
        'index_freq': frame.index.freqstr if isinstance(frame.index, pd.DatetimeIndex) else None,
        'values': [[_scalar(value) for value in row] for row in frame.itertuples(index=False, name=None)],
    }


def decode_frame(value):
    frame = pd.DataFrame(value['values'], columns=value['columns'])
    for column, dtype in zip(value['columns'], value['dtypes']):
        if dtype.startswith('datetime64'):
            frame[column] = pd.to_datetime(frame[column], utc=',' in dtype).astype(dtype)
        else:
            frame[column] = frame[column].astype(dtype)
    if value['index_kind'] == 'datetime':
        frame.index = pd.DatetimeIndex(value['index'], dtype=value['index_dtype'],
                                      name=value['index_name'], freq=value.get('index_freq'))
    else:
        frame.index = pd.Index(value['index'], dtype=value['index_dtype'], name=value['index_name'])
    return frame


__all__ = ["decode_frame", "encode_frame"]
