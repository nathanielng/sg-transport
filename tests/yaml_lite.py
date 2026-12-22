"""Just enough YAML reading for the tests: the inline Lambda code (ZipFile: |) blocks of a CloudFormation template."""


def zipfile_blocks(text):
    lines, out, i = text.splitlines(), [], 0
    while i < len(lines):
        line = lines[i]
        if line.strip() == "ZipFile: |":
            base = len(line) - len(line.lstrip())
            body, i = [], i + 1
            while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > base):
                body.append(lines[i])
                i += 1
            indent = min(len(l) - len(l.lstrip()) for l in body if l.strip())
            out.append("\n".join(l[indent:] for l in body))
        else:
            i += 1
    return out
