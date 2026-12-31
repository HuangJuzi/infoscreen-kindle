"""屏幕刷新策略（纯函数 decide）与 fbink 执行（Screen）。

设计文档 §7：
- 每 refresh.interval_sec 渲染一帧 → 8 位灰度图 → 与上一帧比较
- 有变化：裁出变化矩形 → `-b -g` 只写帧缓冲 → `-s -W <waveform>` 局部刷新
  - 区域含灰度用 GC16，纯黑白用 DU
- 整页重绘 / 强制全刷 / 页面切换 / 变化面积 > 半屏 / 距上次全刷 ≥ full_refresh_min：
  `-k`（或 `-fk`）+ 整页 `-g`
- 失败保留旧帧，不抛异常
"""
import json
import os
import time

from PIL import Image

import fbink
import framediff

HALF_AREA = fbink.WIDTH * fbink.HEIGHT / 2.0


def load_screen_cfg(data_dir, default_path=None):
    """读 data/screen.json，缺省回退到 config/screen.default.json 的默认值。"""
    defaults = {
        "waveform_bw": "DU",
        "waveform_gray": "GC16",
        "full_refresh_min": 10,
        "full_refresh_flash": False,
    }
    for path in (os.path.join(data_dir, "screen.json") if data_dir else None,
                 default_path):
        if not path:
            continue
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            for k in defaults:
                if k in data:
                    defaults[k] = data[k]
            break
    return defaults


def decide(prev, curr, now_ts, last_full_ts, refresh_cfg, screen_cfg,
           force_full=False, page_changed=False):
    """决定怎么刷。

    返回 dict：
      {"mode": "none"|"partial"|"full",
       "bbox": (left, top, right, bottom) | None,
       "area": int, "has_gray": bool, "waveform": str | None,
       "reason": str}
    """
    if force_full or page_changed or prev is None or prev.size != curr.size:
        return {"mode": "full", "bbox": None, "area": 0, "has_gray": True,
                "waveform": None,
                "reason": "force" if force_full else ("page" if page_changed else "first")}
    bbox = framediff.changed_bbox(prev, curr)
    area = framediff.changed_area(bbox)
    if bbox is None or area == 0:
        return {"mode": "none", "bbox": None, "area": 0, "has_gray": False,
                "waveform": None, "reason": "same"}
    full_min = screen_cfg.get("full_refresh_min",
                              refresh_cfg.get("full_refresh_min", 10))
    elapsed = now_ts - last_full_ts if last_full_ts else None
    if elapsed is not None and elapsed >= full_min * 60:
        return {"mode": "full", "bbox": bbox, "area": area, "has_gray": True,
                "waveform": None, "reason": "full_refresh_min"}
    if area > HALF_AREA:
        return {"mode": "full", "bbox": bbox, "area": area, "has_gray": True,
                "waveform": None, "reason": "half_screen"}
    has_gray = framediff.region_has_gray(curr, bbox)
    waveform = screen_cfg.get("waveform_gray", "GC16") if has_gray \
        else screen_cfg.get("waveform_bw", "DU")
    return {"mode": "partial", "bbox": bbox, "area": area, "has_gray": has_gray,
            "waveform": waveform, "reason": "diff"}


class Screen:
    """把渲染好的整页图刷到屏幕上，并记住上一帧 / 上次全刷时间。

    runner(args) 默认 fbink.run；测试里替换成假实现。
    """

    def __init__(self, data_dir, screen_cfg=None, runner=None, log_path=None):
        self.data_dir = data_dir
        self.cfg = screen_cfg or load_screen_cfg(data_dir)
        self.runner = runner or fbink.run
        self.log_path = log_path or (os.path.join(data_dir, "logs", "render.log")
                                     if data_dir else None)
        self.prev = None
        self.last_full_ts = 0.0
        self.frame_path = os.path.join(data_dir, "frame.png") if data_dir else None
        self.crop_path = os.path.join(data_dir, "frame_crop.png") if data_dir else None

    def _log(self, line):
        if not self.log_path:
            return
        try:
            os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), line))
        except OSError:
            pass

    def _run(self, args):
        try:
            rc, _out, err = self.runner(args)
        except Exception as exc:  # noqa: BLE001 - 刷屏失败不能让守护进程挂掉
            return -1, "%s: %s" % (type(exc).__name__, exc)
        return rc, (err or "").strip()

    def apply(self, img, force_full=False, page_changed=False, now_ts=None):
        """刷一帧。返回决定结果 dict，另加 "ok" 与 "error"。"""
        now_ts = time.time() if now_ts is None else now_ts
        refresh_cfg = {"full_refresh_min": self.cfg.get("full_refresh_min", 10)}
        d = decide(self.prev, img, now_ts, self.last_full_ts, refresh_cfg, self.cfg,
                   force_full=force_full, page_changed=page_changed)
        if d["mode"] == "none":
            d["ok"] = True
            return d
        ok = True
        errors = []
        if d["mode"] == "full":
            path = self.frame_path or os.path.join("/tmp", "frame.png")
            try:
                img.save(path)
            except OSError as exc:
                ok = False
                errors.append("save: %s" % exc)
            flash = bool(self.cfg.get("full_refresh_flash", False))
            rc, err = self._run(fbink.clear_args(flash=flash))
            if rc != 0:
                ok = False
                errors.append("clear rc=%s %s" % (rc, err))
            rc, err = self._run(fbink.image_args(path, 0, 0))
            if rc != 0:
                ok = False
                errors.append("image rc=%s %s" % (rc, err))
            if ok:
                self.prev = img.copy()
                self.last_full_ts = now_ts
        else:
            left, top, right, bottom = d["bbox"]
            width, height = right - left, bottom - top
            # 变化矩形收缩到屏幕内，-s 的矩形必须在屏幕内
            left = max(0, min(left, fbink.WIDTH - 1))
            top = max(0, min(top, fbink.HEIGHT - 1))
            width = max(1, min(width, fbink.WIDTH - left))
            height = max(1, min(height, fbink.HEIGHT - top))
            crop = img.crop((left, top, left + width, top + height))
            path = self.crop_path or os.path.join("/tmp", "frame_crop.png")
            try:
                crop.save(path)
            except OSError as exc:
                ok = False
                errors.append("save crop: %s" % exc)
            if ok:
                rc, err = self._run(fbink.image_args(path, left, top, norefresh=True))
                if rc != 0:
                    ok = False
                    errors.append("write rc=%s %s" % (rc, err))
            if ok:
                rc, err = self._run(fbink.refresh_args(top, left, width, height,
                                                       d["waveform"]))
                if rc != 0:
                    ok = False
                    errors.append("refresh rc=%s %s" % (rc, err))
            if ok:
                self.prev = img.copy()
        d["ok"] = ok
        d["error"] = "; ".join(errors) if errors else ""
        self._log("render mode=%s reason=%s bbox=%s area=%s waveform=%s ok=%s%s" % (
            d["mode"], d["reason"], d["bbox"], d["area"], d.get("waveform"),
            d["ok"], (" err=" + d["error"]) if d["error"] else ""))
        return d
