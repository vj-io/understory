"""The `read_document` tool: one file from a grower becomes a land record, a photo, or a document nobody could read.

Which of the two it is depends on what the grower was asked for and on the file. Where a photo was taken is read from
its EXIF data by code and compared with the plot; the model never sees or answers that question.
"""
from __future__ import annotations

import io
import math
import struct

import shapely
from PIL import ExifTags, Image

from ..config import settings
from ..db import store
from ..domain.models import LandRecordExtraction
from ..geo.validate import as_polygon
from ..workflow.context import Tool, ToolResult
from .desk import agents, model_name

GPS_TOLERANCE_M = 50        # phone positions under a coffee canopy are often tens of metres off


def _exif(img: Image.Image) -> dict | None:
    """Position and date from the file's EXIF data, or None when it has no usable position."""
    try:
        exif = img.getexif()
        gps, photo = exif.get_ifd(ExifTags.IFD.GPSInfo), exif.get_ifd(ExifTags.IFD.Exif)
        lat, lon = (sum(float(part) / 60 ** n for n, part in enumerate(gps[tag]))
                    for tag in (ExifTags.GPS.GPSLatitude, ExifTags.GPS.GPSLongitude))
    except (KeyError, TypeError, ValueError, SyntaxError, OSError, struct.error):    # absent, or damaged
        return None
    lat = -lat if gps.get(ExifTags.GPS.GPSLatitudeRef) == "S" else lat
    lon = -lon if gps.get(ExifTags.GPS.GPSLongitudeRef) == "W" else lon
    if not (abs(lat) <= 90 and abs(lon) <= 180) or lat == lon == 0:      # also false for NaN, which 0/0 becomes
        return None
    taken = str(photo.get(ExifTags.Base.DateTimeOriginal, ""))[:10].replace(":", "-")
    return {"lat": round(lat, 6), "lon": round(lon, 6), "taken": taken or None}


def _inside_plot(plot: dict, lat: float, lon: float) -> bool:
    """Whether a position lies in the plot, or within the tolerance of it. A point plot is a circle of its declared
    area, as in screening."""
    per_degree = (111_320 * math.cos(math.radians(lat)), 110_574)        # metres; exact to 0.3% over one plot
    outline = shapely.transform(as_polygon(plot["geometry"]), lambda xy: (xy - (lon, lat)) * per_degree)
    reach = GPS_TOLERANCE_M
    if plot["geometry"]["type"] == "Point":
        reach += math.sqrt((plot["declared_area_ha"] or 0) * 10_000 / math.pi)
    return outline.distance(shapely.Point(0, 0)) <= reach


def _is_blank(rec: LandRecordExtraction) -> bool:
    return rec.document_type == "other" and not any((rec.holder_names, rec.village, rec.survey_number, rec.extent_text,
                                                     rec.crop_entries, rec.issue_date, rec.registration_number))


def read_document(ctx, args: dict) -> ToolResult:
    with store.tx() as c:
        blob = store.blob(c, args["blob_id"])
    data, media_type = bytes(blob["bytes"]), blob["media_type"]

    def result(kind: str, payload: dict) -> ToolResult:
        return ToolResult(kind, payload, blobs=[(data, media_type)], source=model_name("reasoning"))

    if not settings().models_enabled:
        return result("unread_document", {"reason": "no model is configured to read documents"})
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            exif = _exif(img)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return result("unread_document", {"reason": "the file is not an image that can be opened"})

    asked = ctx.plot["open_requests"]
    if not (asked and asked[0]["kind"] == "photos"):                     # only the first request was sent
        rec = agents().read_record(ctx, data, media_type)
        if rec is None:
            return result("unread_document", {"reason": "the document could not be read"})
        if not _is_blank(rec):
            return result("land_record", {"extraction": rec.model_dump(mode="json")})
    photo = agents().look_at_photo(ctx, data, media_type)
    if photo is None:
        return result("unread_document", {"reason": "the photo could not be assessed"})
    inside = _inside_plot(ctx.plot, exif["lat"], exif["lon"]) if exif else None
    return result("photo", {"assessment": photo.model_dump(mode="json") | {"exif_inside_plot": inside}, "exif": exif})


TOOLS = [Tool("read_document", "1", read_document)]
