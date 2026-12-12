import csv
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_records(path, extension, fields, records):
    destination = Path(path)
    encoding = "utf-8-sig" if extension == "csv" else "utf-8"
    temporary = NamedTemporaryFile(mode="w", encoding=encoding, newline="", dir=destination.parent, delete=False)
    count = 0
    try:
        with temporary as stream:
            if extension == "csv":
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                for record in records:
                    writer.writerow({key: "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r", "\n"))
                                     else value for key, value in record.items()})
                    count += 1
            else:
                stream.write("[")
                for record in records:
                    stream.write(",\n" if count else "\n")
                    stream.write(json.dumps(record, ensure_ascii=False))
                    count += 1
                stream.write("\n]\n")
        Path(temporary.name).replace(destination)
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    return count
