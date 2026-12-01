from itertools import pairwise


def chapter_marks(order, scenes, audio, intro_frames, total_frames):
    marks = []
    offset = intro_frames
    previous = None
    for scene_id in order:
        title = scenes[scene_id].get("chapter")
        if title and title != previous:
            marks.append({"title": title, "start": offset})
        previous = title
        offset += audio[scene_id][1]["cuemap"]["total_frames"]
    if marks and marks[0]["start"] == intro_frames:
        marks[0]["start"] = 0
    for current, following in pairwise([*marks, {"start": total_frames}]):
        current["end"] = following["start"]
    return marks


def ffmetadata(marks):
    def escaped(value):
        return "".join("\\" + char if char in "\\=;#\n" else char for char in value.replace("\r", ""))

    lines = [";FFMETADATA1"]
    for mark in marks:
        lines.extend(("[CHAPTER]", "TIMEBASE=1/30", f"START={mark['start']}",
                      f"END={mark['end']}", f"title={escaped(mark['title'])}"))
    return "\n".join(lines) + "\n"
