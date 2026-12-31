"""两帧 8 位灰度图的差异区域（纯 Pillow，PC 上可测）。

渲染循环用它决定：刷哪一块、用哪种波形、要不要全刷。
"""
from PIL import ImageChops


def changed_bbox(prev, curr):
    """返回 (left, top, right, bottom)，右下为开区间；完全相同返回 None。

    prev / curr 必须是同尺寸同模式的图。
    """
    return ImageChops.difference(prev, curr).getbbox()


def changed_area(bbox):
    """差异矩形的像素数；None 表示没有变化。"""
    if bbox is None:
        return 0
    left, top, right, bottom = bbox
    return (right - left) * (bottom - top)


def region_has_gray(img, bbox):
    """区域内是否存在 0 < v < 255 的像素（有就说明要用 GC16 而不是 DU）。"""
    left, top, right, bottom = bbox
    hist = img.crop(bbox).histogram()
    return sum(hist[1:255]) > 0
