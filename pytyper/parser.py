from . import config


def _is_blank(s: str) -> bool:
    return all(c in " \t\r" for c in s)


class CodeParser:
    @staticmethod
    def parse(src: str):
        lines = src.split("\n")
        if len(lines) > 1 and lines[-1] == "":
            # `split` leaves an artificial empty entry for a trailing newline;
            # keeping it would type one newline too many.
            lines.pop()
        units = []
        cur = ""
        brace = 0
        in_unit = False
        indent0 = -1
        has_brace = "{" in src
        python_mode = not has_brace

        for i, ln in enumerate(lines):
            cur += ln + "\n"

            if python_mode:
                if _is_blank(ln):
                    continue
                ind = 0
                while ind < len(ln) and ln[ind] in " \t":
                    ind += 1
                if not in_unit:
                    indent0 = ind
                    in_unit = True
                    continue
                if ind == 0 and i > 0:
                    # end unit before this line
                    idx = cur.rfind("\n", 0, len(cur) - 1)
                    if idx >= 0:
                        cur = cur[: idx + 1]
                    units.append(cur)
                    cur = ln + "\n"
                    indent0 = ind
            else:
                for ch in ln:
                    if ch == "{":
                        brace += 1
                    elif ch == "}":
                        brace -= 1
                if brace < 0:
                    brace = 0
                if not in_unit and brace > 0:
                    in_unit = True
                if (in_unit and brace == 0 and not _is_blank(ln)
                        and (i + 1 >= len(lines) or _is_blank(lines[i + 1]))):
                    units.append(cur)
                    cur = ""
                    in_unit = False

        if cur.strip() and not _is_blank(cur):
            units.append(cur)

        # fallback
        if len(units) <= 1:
            units = []
            buf = ""
            cnt = 0
            for i, ln in enumerate(lines):
                buf += ln + "\n"
                cnt += 1
                if cnt >= config.cfg.UNIT_FALLBACK_LINES and _is_blank(ln):
                    units.append(buf)
                    buf = ""
                    cnt = 0
            if buf.strip():
                units.append(buf)

        if not units:
            units.append(src)
        return units

    @staticmethod
    def size_of(unit: str) -> int:
        return unit.count("\n") + 1
