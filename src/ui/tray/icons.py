from src.ui.tray.win32 import (
    BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, ICONINFO,
    IS_WINDOWS, gdi32, user32
)
import ctypes
import math


ICON_PALETTES = {
    "idle": ((37, 99, 235), (29, 78, 216)),        # 巨量蓝
    "running": ((5, 150, 105), (4, 120, 87)),      # 运行绿
    "waiting": ((217, 119, 6), (180, 83, 9)),      # 定时等待橙
}


def _create_status_hicon(state="idle", size=32):
    """用纯 Win32 GDI 绘制 32x32 带抗锯齿圆角徽章与闪电图标的 HICON，无第三方依赖。"""
    if not IS_WINDOWS:
        return None
    top_rgb, bottom_rgb = ICON_PALETTES.get(state, ICON_PALETTES["idle"])
    pixels = bytearray(size * size * 4)

    # 简单闪电多边形点位（归一化到 [0, 1]）
    bolt_upper = [(0.56, 0.16), (0.31, 0.54), (0.50, 0.54), (0.56, 0.16)]
    bolt_lower = [(0.44, 0.84), (0.69, 0.46), (0.50, 0.46), (0.44, 0.84)]

    def point_in_tri(px, py, tri):
        (x1, y1), (x2, y2), (x3, y3) = tri[0], tri[1], tri[2]
        d1 = (px - x2) * (y1 - y2) - (x1 - x2) * (py - y2)
        d2 = (px - x3) * (y2 - y3) - (x2 - x3) * (py - y3)
        d3 = (px - x1) * (y3 - y1) - (x3 - x1) * (py - y1)
        has_neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
        has_pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
        return not (has_neg and has_pos)

    radius = size * 0.24
    half = size / 2.0
    box_half = half - 1.5 - radius

    for y in range(size):
        t = y / max(1, size - 1)
        bg_r = int(top_rgb[0] * (1 - t) + bottom_rgb[0] * t)
        bg_g = int(top_rgb[1] * (1 - t) + bottom_rgb[1] * t)
        bg_b = int(top_rgb[2] * (1 - t) + bottom_rgb[2] * t)
        for x in range(size):
            dx = max(abs(x + 0.5 - half) - box_half, 0.0)
            dy = max(abs(y + 0.5 - half) - box_half, 0.0)
            dist = math.hypot(dx, dy) - radius
            alpha = max(0.0, min(1.0, 0.5 - dist))
            if alpha <= 0.0:
                continue

            nx = (x + 0.5) / size
            ny = (y + 0.5) / size
            in_bolt = point_in_tri(nx, ny, bolt_upper) or point_in_tri(nx, ny, bolt_lower)

            if in_bolt:
                r, g, b = 255, 255, 255
            else:
                r, g, b = bg_r, bg_g, bg_b

            a = int(alpha * 255)
            idx = (y * size + x) * 4
            # BGRA (top-down DIB when biHeight < 0)
            pixels[idx] = b
            pixels[idx + 1] = g
            pixels[idx + 2] = r
            pixels[idx + 3] = a

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = size
    bmi.bmiHeader.biHeight = -size
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB

    bits_ptr = ctypes.c_void_p()
    hdc = user32.GetDC(None)
    hbm_color = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0)
    user32.ReleaseDC(None, hdc)
    if not hbm_color or not bits_ptr.value:
        if hbm_color:
            gdi32.DeleteObject(hbm_color)
        return None

    ctypes.memmove(bits_ptr.value, bytes(pixels), len(pixels))
    hbm_mask = gdi32.CreateBitmap(size, size, 1, 1, None)

    icon_info = ICONINFO()
    icon_info.fIcon = True
    icon_info.xHotspot = 0
    icon_info.yHotspot = 0
    icon_info.hbmMask = hbm_mask
    icon_info.hbmColor = hbm_color
    hicon = user32.CreateIconIndirect(ctypes.byref(icon_info))

    gdi32.DeleteObject(hbm_color)
    if hbm_mask:
        gdi32.DeleteObject(hbm_mask)
    return hicon
