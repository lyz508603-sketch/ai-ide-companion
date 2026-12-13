"""超轻量原生 Live2D OpenGL 渲染器 (live2d-py + 顶级透明 QOpenGLWidget)

设计要点：
- 不创建子 QOpenGLWidget（避免 Windows DWM 下透明窗体子 OpenGL 控件不可见的经典坑），
  而是直接运行在顶级透明 PetWindow(QOpenGLWidget) 的 OpenGL 上下文中。
- 支持 Cubism 2 (*.model.json) 与 Cubism 3/4/5 (*.model3.json)，内存仅 ~40MB。
- 支持全局鼠标视线追随 + 8 套 Live2D 表情包动作 + AI 状态骨骼自动微调。
"""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from OpenGL.GL import (
        GL_COLOR_BUFFER_BIT,
        GL_DEPTH_BUFFER_BIT,
        glClear,
        glClearColor,
    )
except Exception:
    glClearColor = None
    glClear = None
    GL_COLOR_BUFFER_BIT = 0
    GL_DEPTH_BUFFER_BIT = 0

try:
    import live2d.v3 as _live2d_v3
except Exception:
    _live2d_v3 = None

try:
    import live2d.v2 as _live2d_v2
except Exception:
    _live2d_v2 = None


_L2D_V3_INITED = False
_L2D_V3_GL_INITED = False
_L2D_V2_INITED = False
_L2D_V2_GL_INITED = False


def is_live2d_available() -> bool:
    return (_live2d_v3 is not None) or (_live2d_v2 is not None)


def clear_transparent_gl() -> None:
    if glClearColor is not None and glClear is not None:
        glClearColor(0.0, 0.0, 0.0, 0.0)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
    elif _live2d_v3 is not None:
        _live2d_v3.clearBuffer(0.0, 0.0, 0.0, 0.0)


PARAM_V2_ALIAS: Dict[str, str] = {
    "ParamAngleX": "PARAM_ANGLE_X",
    "ParamAngleY": "PARAM_ANGLE_Y",
    "ParamAngleZ": "PARAM_ANGLE_Z",
    "ParamEyeLOpen": "PARAM_EYE_L_OPEN",
    "ParamEyeROpen": "PARAM_EYE_R_OPEN",
    "ParamEyeLSmile": "PARAM_EYE_L_SMILE",
    "ParamEyeRSmile": "PARAM_EYE_R_SMILE",
    "ParamEyeBallX": "PARAM_EYE_BALL_X",
    "ParamEyeBallY": "PARAM_EYE_BALL_Y",
    "ParamBrowLY": "PARAM_BROW_L_Y",
    "ParamBrowRY": "PARAM_BROW_R_Y",
    "ParamBrowLAngle": "PARAM_BROW_L_ANGLE",
    "ParamBrowRAngle": "PARAM_BROW_R_ANGLE",
    "ParamMouthForm": "PARAM_MOUTH_FORM",
    "ParamMouthOpenY": "PARAM_MOUTH_OPEN_Y",
    "ParamCheek": "PARAM_CHEEK",
    "ParamBodyAngleX": "PARAM_BODY_ANGLE_X",
    "ParamBodyAngleY": "PARAM_BODY_ANGLE_Y",
    "ParamBodyAngleZ": "PARAM_BODY_ANGLE_Z",
}

MEME_ACTIONS: Dict[str, Dict[str, Any]] = {
    "stare": {
        "label": "盯——（无语）",
        "fx": "sweat_lines",
        "bubble": "盯——你就不能省着点用额度嘛……",
        "duration": 4.2,
        "params": {
            "ParamAngleX": -14.0,
            "ParamAngleY": -4.0,
            "ParamAngleZ": -8.0,
            "ParamEyeLOpen": 0.36,
            "ParamEyeROpen": 0.36,
            "ParamEyeBallX": 0.45,
            "ParamMouthForm": -0.6,
            "ParamMouthOpenY": 0.0,
            "ParamBrowLY": -0.4,
            "ParamBrowRY": -0.4,
        },
    },
    "hiss": {
        "label": "傲娇哈气（炸毛）",
        "fx": "anger",
        "bubble": "哈——！！别乱戳我啦！(╯°□°）╯",
        "duration": 3.8,
        "shake": True,
        "params": {
            "ParamAngleX": 6.0,
            "ParamAngleY": 8.0,
            "ParamAngleZ": -12.0,
            "ParamEyeLOpen": 1.0,
            "ParamEyeROpen": 1.0,
            "ParamBrowLY": -0.7,
            "ParamBrowRY": -0.7,
            "ParamBrowLAngle": -0.9,
            "ParamBrowRAngle": -0.9,
            "ParamMouthForm": -0.8,
            "ParamMouthOpenY": 0.72,
            "ParamCheek": 0.85,
        },
    },
    "love": {
        "label": "星星眼（贴贴开心）",
        "fx": "hearts",
        "bubble": "嘿嘿~ 摸头最舒服了喵 (*/ω＼*)",
        "duration": 4.0,
        "sway_head": True,
        "params": {
            "ParamAngleZ": 10.0,
            "ParamAngleY": 6.0,
            "ParamEyeLOpen": 0.0,
            "ParamEyeROpen": 0.0,
            "ParamEyeLSmile": 1.0,
            "ParamEyeRSmile": 1.0,
            "ParamMouthForm": 1.0,
            "ParamMouthOpenY": 0.35,
            "ParamCheek": 1.0,
        },
    },
    "question": {
        "label": "问号（思考人生）",
        "fx": "question",
        "bubble": "嗯……这个问题值得好好想想喵？",
        "duration": 4.2,
        "params": {
            "ParamAngleX": 10.0,
            "ParamAngleY": 10.0,
            "ParamAngleZ": 22.0,
            "ParamEyeBallX": 0.65,
            "ParamEyeBallY": 0.65,
            "ParamBrowLY": 0.6,
            "ParamBrowRY": -0.2,
            "ParamMouthForm": -0.2,
            "ParamMouthOpenY": 0.12,
        },
    },
    "crash": {
        "label": "宕机（燃尽了）",
        "fx": "storm",
        "bubble": "呜……CPU 烧冒烟了，让我缓一缓……",
        "duration": 4.5,
        "params": {
            "ParamAngleY": -22.0,
            "ParamAngleZ": -14.0,
            "ParamBodyAngleZ": -6.0,
            "ParamEyeLOpen": 0.42,
            "ParamEyeROpen": 0.42,
            "ParamEyeBallY": -0.6,
            "ParamBrowLY": -0.7,
            "ParamBrowRY": -0.7,
            "ParamMouthForm": -0.9,
            "ParamMouthOpenY": 0.25,
        },
    },
    "sleepy": {
        "label": "摸鱼打盹（Zzz）",
        "fx": "zzz",
        "bubble": "呼呼……先眯一会儿，有活随时喊我……",
        "duration": 5.0,
        "nod_slow": True,
        "params": {
            "ParamAngleY": -15.0,
            "ParamAngleZ": 10.0,
            "ParamEyeLOpen": 0.0,
            "ParamEyeROpen": 0.0,
            "ParamMouthForm": 0.2,
            "ParamMouthOpenY": 0.08,
        },
    },
    "cheer": {
        "label": "完工撒花（耶！）",
        "fx": "sparkles",
        "bubble": "搞定收工啦！快夸夸我喵 (≧▽≦)/",
        "duration": 4.0,
        "sway_head": True,
        "params": {
            "ParamAngleY": 10.0,
            "ParamEyeLOpen": 0.15,
            "ParamEyeROpen": 0.15,
            "ParamEyeLSmile": 1.0,
            "ParamEyeRSmile": 1.0,
            "ParamMouthForm": 1.0,
            "ParamMouthOpenY": 0.65,
            "ParamCheek": 0.7,
        },
    },
    "shy": {
        "label": "害羞躲闪（戳脸）",
        "fx": "hearts",
        "sticker": "poke",
        "bubble": "呀！干嘛突然戳人脸蛋啦……",
        "duration": 3.8,
        "params": {
            "ParamAngleX": 20.0,
            "ParamAngleY": -6.0,
            "ParamAngleZ": -14.0,
            "ParamEyeBallX": -0.8,
            "ParamEyeLSmile": 0.5,
            "ParamEyeRSmile": 0.5,
            "ParamMouthForm": 0.2,
            "ParamMouthOpenY": 0.2,
            "ParamCheek": 1.0,
        },
    },
    "wink": {
        "label": "俏皮 Wink（眨单眼）",
        "fx": "hearts",
        "sticker": "heart",
        "bubble": "Biu~ 送你一个元气 Wink，写代码加油喵！",
        "duration": 3.8,
        "sway_head": True,
        "params": {
            "ParamAngleZ": 12.0,
            "ParamAngleY": 5.0,
            "ParamEyeLOpen": 0.0,
            "ParamEyeLSmile": 1.0,
            "ParamEyeROpen": 1.0,
            "ParamMouthForm": 1.0,
            "ParamMouthOpenY": 0.35,
            "ParamCheek": 0.85,
        },
    },
    "peek": {
        "label": "躲猫猫偷看（暗中观察）",
        "fx": "sparkles",
        "sticker": "stare",
        "bubble": "嘻嘻，我藏在边边角角不挡你干活，偷偷瞄你一眼~",
        "duration": 4.2,
        "params": {
            "ParamAngleX": -18.0,
            "ParamAngleZ": 14.0,
            "ParamEyeBallX": 0.75,
            "ParamMouthForm": 0.6,
            "ParamCheek": 0.4,
        },
    },
    "milktea": {
        "label": "摸鱼喝奶茶（吨吨吨）",
        "fx": "sparkles",
        "sticker": "milktea",
        "bubble": "咕嘟咕嘟~ 写累了就一起喝口奶茶摸会儿鱼吧！",
        "duration": 4.5,
        "sway_head": True,
        "params": {
            "ParamAngleY": 6.0,
            "ParamEyeLOpen": 0.2,
            "ParamEyeROpen": 0.2,
            "ParamEyeLSmile": 1.0,
            "ParamEyeRSmile": 1.0,
            "ParamMouthForm": 0.8,
            "ParamMouthOpenY": 0.28,
            "ParamCheek": 0.75,
        },
    },
    "proud": {
        "label": "得意叉腰（哼哼）",
        "fx": "sparkles",
        "sticker": "like",
        "bubble": "哼哼~ 这波操作是不是超厉害？快夸本喵！",
        "duration": 4.0,
        "params": {
            "ParamAngleY": 14.0,
            "ParamAngleZ": -8.0,
            "ParamEyeLOpen": 0.15,
            "ParamEyeROpen": 0.15,
            "ParamEyeLSmile": 1.0,
            "ParamEyeRSmile": 1.0,
            "ParamMouthForm": 1.0,
            "ParamMouthOpenY": 0.45,
            "ParamCheek": 0.6,
        },
    },
    "dizzy": {
        "label": "晕头转向（转圈圈）",
        "fx": "question",
        "sticker": "crash",
        "bubble": "呜哇哇…被你晃晕了，满眼都是小星星……",
        "duration": 4.0,
        "shake": True,
        "params": {
            "ParamAngleZ": 20.0,
            "ParamEyeLOpen": 0.5,
            "ParamEyeROpen": 0.5,
            "ParamEyeBallY": 0.6,
            "ParamMouthForm": -0.5,
            "ParamMouthOpenY": 0.35,
            "ParamCheek": 0.6,
        },
    },
    "beg": {
        "label": "可怜巴巴（求投喂）",
        "fx": "sweat_drop",
        "sticker": "cuddle",
        "bubble": "喵呜…好久没理我了，摸摸头再走嘛……",
        "duration": 4.2,
        "params": {
            "ParamAngleY": -10.0,
            "ParamAngleZ": 14.0,
            "ParamEyeLOpen": 1.0,
            "ParamEyeROpen": 1.0,
            "ParamEyeBallY": 0.65,
            "ParamBrowLY": -0.6,
            "ParamBrowRY": -0.6,
            "ParamMouthForm": -0.35,
            "ParamMouthOpenY": 0.18,
            "ParamCheek": 0.5,
        },
    },
    "blep": {
        "label": "略略略（吐舌鬼脸）",
        "fx": "sparkles",
        "sticker": "blep",
        "bubble": "略略略~ 才没有在偷懒呢！",
        "duration": 3.8,
        "sway_head": True,
        "params": {
            "ParamAngleZ": 15.0,
            "ParamEyeLOpen": 0.0,
            "ParamEyeLSmile": 1.0,
            "ParamEyeROpen": 1.0,
            "ParamMouthForm": 0.8,
            "ParamMouthOpenY": 0.5,
            "ParamCheek": 0.7,
        },
    },
    "slacking": {
        "label": "光明正大摸鱼（躺平）",
        "fx": "zzz",
        "sticker": "slacking",
        "bubble": "呼…代码写不完啦，先摸五分钟鱼喵~",
        "duration": 4.2,
        "nod_slow": True,
        "params": {
            "ParamAngleY": -12.0,
            "ParamAngleZ": -10.0,
            "ParamEyeLOpen": 0.35,
            "ParamEyeROpen": 0.35,
            "ParamMouthForm": 0.4,
            "ParamCheek": 0.4,
        },
    },
    "charge": {
        "label": "元气充电（满血复活）",
        "fx": "sparkles",
        "sticker": "charge",
        "bubble": "嗡——充电 100% 完成，继续冲鸭！",
        "duration": 4.0,
        "sway_head": True,
        "params": {
            "ParamAngleY": 12.0,
            "ParamEyeLOpen": 1.0,
            "ParamEyeROpen": 1.0,
            "ParamMouthForm": 1.0,
            "ParamMouthOpenY": 0.55,
            "ParamCheek": 0.8,
        },
    },
    "plan": {
        "label": "认真写计划（记笔记）",
        "fx": "thinking_ring",
        "sticker": "plan",
        "bubble": "唰唰唰~ 本喵正在帮你把计划写得明明白白！",
        "duration": 4.0,
        "params": {
            "ParamAngleY": -8.0,
            "ParamAngleZ": 8.0,
            "ParamEyeBallY": -0.35,
            "ParamMouthForm": 0.3,
        },
    },
    "goodnight": {
        "label": "晚安好梦（乖巧告别）",
        "fx": "zzz",
        "sticker": "goodnight",
        "bubble": "夜深啦，早点休息哦，晚安喵~",
        "duration": 4.5,
        "nod_slow": True,
        "params": {
            "ParamAngleY": -14.0,
            "ParamAngleZ": 8.0,
            "ParamEyeLOpen": 0.0,
            "ParamEyeROpen": 0.0,
            "ParamEyeLSmile": 1.0,
            "ParamEyeRSmile": 1.0,
            "ParamMouthForm": 0.8,
            "ParamCheek": 0.6,
        },
    },
    "sparkle": {
        "label": "闪亮登场（BlingBling）",
        "fx": "sparkles",
        "sticker": "sparkle",
        "bubble": "噔噔噔~ 专属 Gemini 娘闪亮登场！",
        "duration": 4.0,
        "sway_head": True,
        "params": {
            "ParamAngleY": 10.0,
            "ParamEyeLOpen": 1.0,
            "ParamEyeROpen": 1.0,
            "ParamMouthForm": 1.0,
            "ParamMouthOpenY": 0.45,
            "ParamCheek": 0.75,
        },
    },
}

STATUS_POSE_OVERRIDES: Dict[str, Dict[str, float]] = {
    "thinking": {
        "ParamAngleZ": 18.0,
        "ParamAngleY": 9.0,
        "ParamEyeBallX": 0.55,
        "ParamEyeBallY": 0.55,
        "ParamBrowLY": 0.45,
        "ParamBrowRY": -0.1,
    },
    "working": {
        "ParamAngleY": -10.0,
        "ParamEyeBallY": -0.35,
        "ParamBrowLY": -0.25,
        "ParamBrowRY": -0.25,
        "ParamMouthForm": 0.1,
    },
    "waiting_confirm": {
        "ParamAngleY": 8.0,
        "ParamAngleZ": 8.0,
        "ParamEyeLOpen": 1.0,
        "ParamEyeROpen": 1.0,
        "ParamMouthForm": 0.85,
        "ParamMouthOpenY": 0.25,
        "ParamCheek": 0.5,
    },
    "quota_low": {
        "ParamAngleY": -12.0,
        "ParamAngleZ": -10.0,
        "ParamBrowLY": -0.75,
        "ParamBrowRY": -0.75,
        "ParamBrowLAngle": 0.7,
        "ParamBrowRAngle": 0.7,
        "ParamMouthForm": -0.85,
        "ParamMouthOpenY": 0.2,
    },
    "error": {
        "ParamAngleY": -20.0,
        "ParamAngleZ": -12.0,
        "ParamEyeLOpen": 0.4,
        "ParamEyeROpen": 0.4,
        "ParamMouthForm": -0.9,
        "ParamBrowLY": -0.7,
        "ParamBrowRY": -0.7,
    },
    "done": {
        "ParamAngleY": 8.0,
        "ParamEyeLSmile": 1.0,
        "ParamEyeRSmile": 1.0,
        "ParamMouthForm": 1.0,
        "ParamMouthOpenY": 0.4,
        "ParamCheek": 0.65,
    },
    "sleep": {
        "ParamAngleY": -16.0,
        "ParamAngleZ": 11.0,
        "ParamEyeLOpen": 0.0,
        "ParamEyeROpen": 0.0,
        "ParamMouthOpenY": 0.05,
    },
}


class Live2DRenderer:
    """运行在顶级 PetWindow(QOpenGLWidget) 上下文中的 Live2D 渲染控制器。"""

    def __init__(self) -> None:
        self._model_path: Optional[Path] = None
        self._model_version: int = 3
        self._live2d_config: Dict[str, Any] = {}
        self._model: Any = None
        self._gl_ready: bool = False
        self._pending_load: bool = False
        self._width: int = 260
        self._height: int = 300
        self._available_params: set[str] = set()
        self._motion_groups: Dict[str, int] = {}
        self._expression_ids: List[str] = []

        self._status: str = "idle"
        self._active_meme: Optional[str] = None
        self._meme_until: float = 0.0
        self._anim_t: float = 0.0
        self._last_tick: float = time.monotonic()
        self._smooth_params: Dict[str, float] = {}
        self._load_error: Optional[str] = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    @property
    def model_path(self) -> Optional[Path]:
        return self._model_path

    @property
    def active_fx(self) -> Optional[str]:
        if self._active_meme and time.monotonic() < self._meme_until:
            return MEME_ACTIONS.get(self._active_meme, {}).get("fx")
        return {
            "thinking": "thinking_ring",
            "working": "coding_sparks",
            "waiting_confirm": "bell",
            "quota_low": "sweat_drop",
            "error": "storm",
            "done": "sparkles",
            "sleep": "zzz",
            "hiss": "anger",
            "poke": "hearts",
        }.get(self._status)

    def init_gl(self) -> None:
        global _L2D_V3_INITED, _L2D_V3_GL_INITED, _L2D_V2_INITED, _L2D_V2_GL_INITED
        self._gl_ready = True
        try:
            if _live2d_v3 is not None:
                if not _L2D_V3_INITED:
                    _live2d_v3.init()
                    _L2D_V3_INITED = True
                if not _L2D_V3_GL_INITED:
                    _live2d_v3.glInit()
                    _L2D_V3_GL_INITED = True
            if _live2d_v2 is not None and self._model_version == 2:
                if not _L2D_V2_INITED:
                    _live2d_v2.init()
                    _L2D_V2_INITED = True
                if not _L2D_V2_GL_INITED:
                    _live2d_v2.glInit()
                    _L2D_V2_GL_INITED = True
        except Exception as exc:
            self._load_error = f"Live2D GL 初始化失败: {exc}"
            return

        if self._pending_load or self._model_path is not None:
            self._pending_load = False
            self._load_model_in_gl()

    def set_model(self, model_path: Optional[Path], version: int = 3, config: Optional[Dict[str, Any]] = None) -> None:
        if model_path is None:
            self._model = None
            self._model_path = None
            return
        if self._model_path == model_path and self._model is not None:
            return
        self._model_path = model_path
        self._model_version = version
        self._live2d_config = config or {}
        self._load_error = None
        if self._gl_ready:
            self._load_model_in_gl()
        else:
            self._pending_load = True

    def resize(self, w: int, h: int) -> None:
        self._width = max(1, int(w))
        self._height = max(1, int(h))
        if self._model is not None:
            try:
                self._model.Resize(self._width, self._height)
            except Exception:
                pass

    def _load_model_in_gl(self) -> None:
        global _L2D_V2_INITED, _L2D_V2_GL_INITED
        if not self._model_path or not self._model_path.is_file():
            return
        try:
            if self._model_version == 2:
                if _live2d_v2 is None:
                    self._load_error = "当前环境未加载 live2d.v2"
                    return
                if not _L2D_V2_INITED:
                    _live2d_v2.init()
                    _L2D_V2_INITED = True
                if not _L2D_V2_GL_INITED:
                    _live2d_v2.glInit()
                    _L2D_V2_GL_INITED = True
                model = _live2d_v2.LAppModel()
            else:
                if _live2d_v3 is None:
                    self._load_error = "当前环境未加载 live2d.v3"
                    return
                model = _live2d_v3.LAppModel()

            model.LoadModelJson(str(self._model_path))
            model.Resize(self._width, self._height)

            if hasattr(model, "SetAutoBlinkEnable"):
                model.SetAutoBlinkEnable(True)
            if hasattr(model, "SetAutoBreathEnable"):
                model.SetAutoBreathEnable(True)

            scale = float(self._live2d_config.get("scale", 1.0))
            offset_x = float(self._live2d_config.get("offset_x", 0.0))
            offset_y = float(self._live2d_config.get("offset_y", 0.06))
            if hasattr(model, "SetScale") and scale != 1.0:
                model.SetScale(scale)
            if hasattr(model, "SetOffset"):
                model.SetOffset(offset_x, offset_y)

            self._model = model
            self._available_params = set()
            if hasattr(model, "GetParamIds"):
                try:
                    self._available_params = set(model.GetParamIds() or [])
                except Exception:
                    pass
            self._motion_groups = {}
            if hasattr(model, "GetMotionGroups"):
                try:
                    mg = model.GetMotionGroups() or {}
                    if isinstance(mg, dict):
                        self._motion_groups = {str(k): int(v) for k, v in mg.items()}
                except Exception:
                    pass
            self._expression_ids = []
            if hasattr(model, "GetExpressionIds"):
                try:
                    self._expression_ids = list(model.GetExpressionIds() or [])
                except Exception:
                    pass
            self._load_error = None
        except Exception as exc:
            self._model = None
            self._load_error = f"Live2D 模型加载失败: {exc}"

    def set_status(self, status: str) -> None:
        self._status = status
        if status == "hiss":
            self.play_meme_action("hiss")
            return
        if status == "poke":
            self.play_meme_action("shy")
            return
        if status == "sleep":
            self._active_meme = None
        self._trigger_model_motion_for_status(status)

    def play_meme_action(self, meme_id: str) -> Optional[Dict[str, Any]]:
        spec = MEME_ACTIONS.get(meme_id)
        if not spec:
            return None
        self._active_meme = meme_id
        self._meme_until = time.monotonic() + float(spec.get("duration", 4.0))
        if self._model is not None:
            try:
                if meme_id in ("hiss", "cheer", "love") and self._motion_groups:
                    for grp in ("TapBody", "Tap", "Flick", "TapHead"):
                        if grp in self._motion_groups:
                            self._model.StartRandomMotion(grp, 2)
                            break
            except Exception:
                pass
        return spec

    def update_look(self, local_x: float, local_y: float) -> None:
        if self._model is None:
            return
        now = time.monotonic()
        dt = min(0.1, max(0.001, now - self._last_tick))
        self._last_tick = now
        self._anim_t += dt

        if self._active_meme and now >= self._meme_until:
            self._active_meme = None
            try:
                if hasattr(self._model, "ResetExpression"):
                    self._model.ResetExpression()
            except Exception:
                pass

        if self._status not in ("sleep", "error") and self._active_meme not in ("sleepy", "crash"):
            try:
                self._model.Drag(float(local_x), float(local_y))
            except Exception:
                pass

    def _resolve_param_name(self, std_name: str) -> Optional[str]:
        if not self._available_params:
            return std_name if self._model_version == 3 else PARAM_V2_ALIAS.get(std_name, std_name)
        if std_name in self._available_params:
            return std_name
        alias = PARAM_V2_ALIAS.get(std_name)
        if alias and alias in self._available_params:
            return alias
        return None

    def _compute_target_params(self) -> Dict[str, float]:
        t = self._anim_t
        targets: Dict[str, float] = {}
        if self._active_meme and time.monotonic() < self._meme_until:
            spec = MEME_ACTIONS.get(self._active_meme, {})
            targets.update(spec.get("params") or {})
            if spec.get("shake"):
                targets["ParamAngleX"] = targets.get("ParamAngleX", 0.0) + math.sin(t * 36.0) * 6.5
                targets["ParamBodyAngleX"] = math.sin(t * 36.0) * 3.0
            if spec.get("sway_head"):
                targets["ParamAngleZ"] = targets.get("ParamAngleZ", 0.0) + math.sin(t * 6.0) * 8.0
            if spec.get("nod_slow"):
                targets["ParamAngleY"] = targets.get("ParamAngleY", -15.0) + math.sin(t * 1.6) * 5.0
            return targets

        base = STATUS_POSE_OVERRIDES.get(self._status)
        if base:
            targets.update(base)
            if self._status == "working":
                targets["ParamAngleY"] = targets.get("ParamAngleY", -10.0) + math.sin(t * 5.2) * 3.5
                targets["ParamAngleZ"] = math.sin(t * 2.6) * 3.0
            elif self._status == "thinking":
                targets["ParamAngleZ"] = targets.get("ParamAngleZ", 18.0) + math.sin(t * 2.0) * 3.5
            elif self._status == "waiting_confirm":
                targets["ParamAngleZ"] = math.sin(t * 4.5) * 9.0
            elif self._status == "quota_low":
                targets["ParamAngleX"] = math.sin(t * 28.0) * 3.5
            elif self._status == "sleep":
                targets["ParamAngleY"] = -16.0 + math.sin(t * 1.4) * 4.5
        return targets

    def _apply_pose_overrides(self) -> None:
        if self._model is None or not hasattr(self._model, "SetParameterValue"):
            return
        targets = self._compute_target_params()
        all_keys = set(self._smooth_params.keys()) | set(targets.keys())
        to_remove: List[str] = []
        for k in all_keys:
            if k in targets:
                cur = self._smooth_params.get(k, targets[k] * 0.2)
                nxt = cur + (targets[k] - cur) * 0.22
                self._smooth_params[k] = nxt
                pname = self._resolve_param_name(k)
                if pname:
                    try:
                        self._model.SetParameterValue(pname, float(nxt), 0.85)
                    except Exception:
                        pass
            else:
                cur = self._smooth_params[k] * 0.78
                if abs(cur) < 0.02:
                    to_remove.append(k)
                else:
                    self._smooth_params[k] = cur
        for k in to_remove:
            self._smooth_params.pop(k, None)

    def _trigger_model_motion_for_status(self, status: str) -> None:
        if self._model is None or not self._motion_groups:
            return
        custom_map = self._live2d_config.get("motions") if isinstance(self._live2d_config.get("motions"), dict) else {}
        if status in custom_map:
            grp = str(custom_map[status])
            if grp in self._motion_groups:
                try:
                    self._model.StartRandomMotion(grp, 2)
                    return
                except Exception:
                    pass
        candidates: Tuple[str, ...] = ()
        if status in ("waiting_confirm", "done"):
            candidates = ("TapBody", "Tap", "Flick", "Idle")
        elif status == "idle":
            candidates = ("Idle",)
        for grp in candidates:
            if grp in self._motion_groups:
                try:
                    self._model.StartRandomMotion(grp, 1)
                    break
                except Exception:
                    pass

    def draw_gl(self) -> None:
        if self._model is None:
            return
        try:
            self._model.Update()
            self._apply_pose_overrides()
            self._model.Draw()
        except Exception:
            pass
