# -*- coding: utf-8 -*-
"""测试路径：让所有测试都能导入 src 下的 wordmem。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))