"""按项目消耗降序生成选材快照。保留禁选行占用的名次。"""
from src.features.boost.boost_flow import LIMIT
from src.features.boost.video_picker import VideoPicker, VideoPageError, turn
from src.models.batch import scope_label


class RankedPicker(VideoPicker):
    ranked = True

    def __init__(self, flow, limit):
        self.limit = limit
        super().__init__(flow)

    def snapshot(self):
        pages, seen = [], set()
        chosen = 0
        previous = None
        end = min(self.limit or self.total, self.total)
        for number in range(1, (end + LIMIT - 1) // LIMIT + 1):
            try:
                if number > 1:
                    turn(self.pager, number)
                costs = self.flow.read_page(number, self.total, seen, previous)
            except AssertionError as exc:
                raise VideoPageError(f"第 {number} 页消耗排名未就绪") from exc
            items = self.read(number, seen)
            if list(costs) != list(items):
                raise VideoPageError("消耗排序更新中，排名与素材 ID 不一致")
            previous = costs[next(reversed(costs))]
            page = {}
            for key, enabled in items.items():
                seen.add(key)
                within = len(seen) <= self.limit if self.limit else chosen < LIMIT
                page[key] = enabled and within
                chosen += int(page[key])
            pages.append(page)
            self.flow.log(f"{scope_label(self.limit)}，已核对 {min(end,len(seen))} 名，可选 {chosen} 条")
            if not self.limit and chosen == LIMIT:
                break
        return pages
