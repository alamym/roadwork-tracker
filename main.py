import os
import json
from datetime import datetime
from typing import List, Optional
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from supabase import create_client, Client
import simplekml
from dateutil import parser
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="St Albans Roadwork Tracker")

# Supabase Setup
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY) if SUPABASE_URL and SUPABASE_KEY else None

# Filter for St Albans postcodes
TARGET_POSTCODES = ["AL1", "AL2", "AL3", "AL4"]

class RoadworkData(BaseModel):
    # This structure should match the Street Manager's push schema
    # Adjusting based on common Open Data standards for roadworks
    work_reference: str
    description: Optional[str] = "No description"
    status: str
    start_date: str
    end_date: str
    latitude: float
    longitude: float
    address: Optional[str] = ""
    postcode: Optional[str] = ""

@app.get("/")
async def root():
    return {"message": "St Albans Roadwork Webhook is active"}

@app.post("/webhook")
async def receive_webhook(request: Request):
    if not supabase:
        raise HTTPException(status_code=500, detail="Supabase not configured")

    try:
        data = await request.json()
        # Street Manager often sends an array of events or a single object
        # Here we assume a list or single object based on standard patterns
        works = data if isinstance(data, list) else [data]

        saved_count = 0
        for work in works:
            # Basic filtering logic
            pc = str(work.get("postcode", "")).upper()
            is_st_albans = any(pc.startswith(prefix) for prefix in TARGET_POSTCODES)

            # Also check address if postcode is missing or incomplete
            addr = str(work.get("address", "")).upper()
            if not is_st_albans and "ST ALBANS" in addr:
                is_st_albans = True

            if is_st_albans:
                # Prepare data for Supabase
                row = {
                    "work_id": work.get("work_reference"),
                    "description": work.get("description"),
                    "status": work.get("status"),
                    "start_date": work.get("start_date"),
                    "end_date": work.get("end_date"),
                    "latitude": work.get("latitude"),
                    "longitude": work.get("longitude"),
                    "address": work.get("address"),
                    "updated_at": datetime.utcnow().isoformat()
                }

                # Upsert to database (work_id should be unique)
                supabase.table("roadworks").upsert(row).execute()
                saved_count += 1

        return {"status": "success", "processed": len(works), "saved": saved_count}
    except Exception as e:
        print(f"Error processing webhook: {e}")
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/stalbans.kml")
async def get_kml():
    if not supabase:
        raise HTTPException(status_code=500, detail="Supabase not configured")

    try:
        # Fetch active or recent roadworks from Supabase
        response = supabase.table("roadworks").select("*").execute()
        rows = response.data

        kml = simplekml.Kml(name="St Albans Roadworks")

        # Define styles for different statuses
        style_ongoing = simplekml.Style()
        style_ongoing.iconstyle.icon.href = "http://maps.google.com/mapfiles/kml/paddle/red-circle.png"

        style_planned = simplekml.Style()
        style_planned.iconstyle.icon.href = "http://maps.google.com/mapfiles/kml/paddle/ylw-circle.png"

        for row in rows:
            pnt = kml.newpoint(name=f"{row['status']}: {row['work_id']}")
            pnt.coords = [(row['longitude'], row['latitude'])]

            description = (
                f"Address: {row['address']}\n"
                f"Description: {row['description']}\n"
                f"Start: {row['start_date']}\n"
                f"End: {row['end_date']}"
            )
            pnt.description = description

            # Apply styles based on status
            status = str(row['status']).lower()
            if "planned" in status:
                pnt.style = style_planned
            else:
                pnt.style = style_ongoing

        return Response(content=kml.kml(), media_type="application/vnd.google-earth.kml+xml")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
