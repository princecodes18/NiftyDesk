"""Shared CSV responses for local dashboard downloads."""

import csv
import io

from fastapi.responses import Response


def csv_download(rows, name):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerows(rows)
    return Response(
        out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
