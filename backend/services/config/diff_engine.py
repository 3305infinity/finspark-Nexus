import difflib


def build_diff(old_yaml: str, new_yaml: str) -> dict:
    old_lines = old_yaml.splitlines()
    new_lines = new_yaml.splitlines()
    diff = list(difflib.unified_diff(old_lines, new_lines, fromfile="old", tofile="new", lineterm=""))
    add = sum(1 for l in diff if l.startswith("+") and not l.startswith("+++"))
    remove = sum(1 for l in diff if l.startswith("-") and not l.startswith("---"))
    summary = f"{add} additions, {remove} removals, line-level configuration changes detected."
    return {"diff_lines": diff, "summary": summary}
