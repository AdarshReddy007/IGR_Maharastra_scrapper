from fastapi import FastAPI, Query, HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
import math
from typing import Optional, List
from difflib import SequenceMatcher

app = FastAPI(
    title="Property Document API",
    description="API to search property documents by buyer name, building name, Google place_id, or location proximity",
    version="1.3.0"
)

# MongoDB connection
MONGO_URI = "mongodb+srv://varshinir:6xTu4HjqF010zk3D@realm.bkeia.mongodb.net/test?retryWrites=true&w=majority"
client = AsyncIOMotorClient(MONGO_URI)
db = client.test
collection = db.Worli_places_geocoded4  # ✅ Ensure this matches your MongoDB collection name


def bounding_box(lat: float, lng: float, radius_m: float):
    earth_radius = 6371000  # meters
    lat_rad = math.radians(lat)

    radius_lat = (radius_m / earth_radius) * (180 / math.pi)
    radius_lng = radius_lat / math.cos(lat_rad)

    min_lat = lat - radius_lat
    max_lat = lat + radius_lat
    min_lng = lng - radius_lng
    max_lng = lng + radius_lng

    return min_lat, max_lat, min_lng, max_lng


def haversine(lat1, lng1, lat2, lng2):
    R = 6371000  # Earth radius in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return R * c


def calculate_name_similarity(name1: str, name2: str) -> float:
    """Calculate similarity between two names using SequenceMatcher."""
    return SequenceMatcher(None, name1.lower(), name2.lower()).ratio()


@app.get("/", tags=["Root"])
async def root():
    """
    Welcome message for the Property Document API.
    """
    return {"message": "Welcome to the Property Document API!"}


@app.get("/documents/by-buyer", tags=["Documents"])
async def get_documents_by_buyer(
    name: str = Query(..., description="Buyer name to search for (supports partial matching)"),
    exact_match: bool = Query(False, description="If true, only exact matches are returned"),
    similarity_threshold: float = Query(0.8, description="Minimum similarity score for fuzzy matching (0-1)"),
    limit: int = Query(100, description="Maximum number of results to return"),
    offset: int = Query(0, description="Number of documents to skip for pagination")
):
    """
    Find all documents where any buyer matches the specified name.
    Supports:
    - Substring matching (case-insensitive)
    - Exact matching (optional)
    - Fuzzy/similar name matching with configurable threshold
    """
    documents = []
    
    if exact_match:
        # Exact match (case-insensitive)
        cursor = collection.find({
            "buyers.name": {
                "$regex": f"^{name}$",
                "$options": "i"
            }
        }).skip(offset).limit(limit)
    else:
        # Substring match (case-insensitive)
        cursor = collection.find({
            "buyers.name": {
                "$regex": name,
                "$options": "i"
            }
        }).skip(offset).limit(limit)
    
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        
        # Calculate match scores for each buyer in the document
        matched_buyers = []
        for buyer in doc.get("buyers", []):
            buyer_name = buyer.get("name", "")
            
            # Check if it's a substring match
            if name.lower() in buyer_name.lower():
                similarity_score = calculate_name_similarity(name, buyer_name)
                matched_buyers.append({
                    "name": buyer_name,
                    "match_type": "exact" if buyer_name.lower() == name.lower() else "substring",
                    "similarity_score": similarity_score
                })
        
        # Add match information to the document
        doc["matched_buyers"] = matched_buyers
        documents.append(doc)

    if not documents:
        raise HTTPException(status_code=404, detail="No documents found for the given buyer name")

    # Sort by best match (highest similarity score)
    documents.sort(key=lambda x: max([b["similarity_score"] for b in x["matched_buyers"]], default=0), reverse=True)

    return {
        "count": len(documents),
        "search_query": name,
        "exact_match": exact_match,
        "documents": documents
    }


@app.get("/documents/by-buyer-fuzzy", tags=["Documents"])
async def get_documents_by_buyer_fuzzy(
    name: str = Query(..., description="Buyer name to search for with fuzzy matching"),
    min_similarity: float = Query(0.7, description="Minimum similarity score (0-1)"),
    limit: int = Query(50, description="Maximum number of results to return")
):
    """
    Advanced fuzzy search for buyer names.
    This endpoint searches all documents and returns those with buyer names
    similar to the search query, even if they don't contain the exact substring.
    """
    all_matches = []
    
    # For fuzzy matching, we need to fetch all documents and compare
    # This is more resource-intensive but provides better fuzzy matching
    cursor = collection.find({})
    
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        best_match = None
        best_score = 0
        
        for buyer in doc.get("buyers", []):
            buyer_name = buyer.get("name", "")
            similarity = calculate_name_similarity(name, buyer_name)
            
            if similarity >= min_similarity and similarity > best_score:
                best_score = similarity
                best_match = {
                    "name": buyer_name,
                    "similarity_score": similarity
                }
        
        if best_match:
            doc["best_match"] = best_match
            all_matches.append((best_score, doc))
    
    # Sort by similarity score (descending)
    all_matches.sort(key=lambda x: x[0], reverse=True)
    
    # Get top results
    results = [doc for _, doc in all_matches[:limit]]
    
    if not results:
        raise HTTPException(
            status_code=404, 
            detail=f"No documents found with buyer names similar to '{name}' (minimum similarity: {min_similarity})"
        )
    
    return {
        "count": len(results),
        "search_query": name,
        "min_similarity": min_similarity,
        "documents": results
    }


@app.get("/documents/buyer-names-like", tags=["Documents"])
async def get_buyer_names_like(
    pattern: str = Query(..., description="Pattern to match buyer names (supports wildcards: % for any characters, _ for single character)"),
    limit: int = Query(20, description="Maximum number of unique names to return")
):
    """
    Get unique buyer names matching a pattern.
    Useful for autocomplete or finding variations of names.
    
    Examples:
    - "John%" - finds all names starting with "John"
    - "%Smith" - finds all names ending with "Smith"
    - "%raj%" - finds all names containing "raj"
    """
    # Convert SQL-like wildcards to regex
    regex_pattern = pattern.replace("%", ".*").replace("_", ".")
    
    # Find all matching documents
    cursor = collection.find({
        "buyers.name": {
            "$regex": regex_pattern,
            "$options": "i"
        }
    })
    
    unique_names = set()
    async for doc in cursor:
        for buyer in doc.get("buyers", []):
            name = buyer.get("name", "")
            if name:
                unique_names.add(name)
    
    # Convert to sorted list
    names_list = sorted(list(unique_names))[:limit]
    
    return {
        "count": len(names_list),
        "pattern": pattern,
        "names": names_list
    }


@app.get("/documents/by-building", tags=["Documents"])
async def get_documents_by_building(
    building_name: str = Query(..., description="Building name to search for (supports partial matching)"),
    exact_match: bool = Query(False, description="If true, only exact matches are returned"),
    similarity_threshold: float = Query(0.8, description="Minimum similarity score for fuzzy matching (0-1)"),
    limit: int = Query(100, description="Maximum number of results to return"),
    offset: int = Query(0, description="Number of documents to skip for pagination")
):
    """
    Find all documents where building name matches the specified name.
    Supports:
    - Substring matching (case-insensitive)
    - Exact matching (optional)
    - Fuzzy/similar name matching with configurable threshold
    """
    documents = []
    
    if exact_match:
        # Exact match (case-insensitive)
        cursor = collection.find({
            "property.building_name": {
                "$regex": f"^{building_name}$",
                "$options": "i"
            }
        }).skip(offset).limit(limit)
    else:
        # Substring match (case-insensitive)
        cursor = collection.find({
            "property.building_name": {
                "$regex": building_name,
                "$options": "i"
            }
        }).skip(offset).limit(limit)
    
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        
        # Calculate match score for building name
        doc_building_name = doc.get("property", {}).get("building_name", "")
        
        if doc_building_name:
            similarity_score = calculate_name_similarity(building_name, doc_building_name)
            
            # Add match information to the document
            doc["building_match"] = {
                "name": doc_building_name,
                "match_type": "exact" if doc_building_name.lower() == building_name.lower() else "substring",
                "similarity_score": similarity_score
            }
            
            # Only include if similarity meets threshold
            if similarity_score >= similarity_threshold:
                documents.append(doc)

    if not documents:
        raise HTTPException(status_code=404, detail="No documents found for the given building name")

    # Sort by best match (highest similarity score)
    documents.sort(key=lambda x: x.get("building_match", {}).get("similarity_score", 0), reverse=True)

    return {
        "count": len(documents),
        "search_query": building_name,
        "exact_match": exact_match,
        "similarity_threshold": similarity_threshold,
        "documents": documents
    }


@app.get("/documents/by-building-fuzzy", tags=["Documents"])
async def get_documents_by_building_fuzzy(
    building_name: str = Query(..., description="Building name to search for with fuzzy matching"),
    min_similarity: float = Query(0.7, description="Minimum similarity score (0-1)"),
    limit: int = Query(50, description="Maximum number of results to return")
):
    """
    Advanced fuzzy search for building names.
    This endpoint searches all documents and returns those with building names
    similar to the search query, even if they don't contain the exact substring.
    """
    all_matches = []
    
    # For fuzzy matching, we need to fetch all documents and compare
    # This is more resource-intensive but provides better fuzzy matching
    cursor = collection.find({"property.building_name": {"$exists": True, "$ne": ""}})
    
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        doc_building_name = doc.get("property", {}).get("building_name", "")
        
        if doc_building_name:
            similarity = calculate_name_similarity(building_name, doc_building_name)
            
            if similarity >= min_similarity:
                doc["building_match"] = {
                    "name": doc_building_name,
                    "similarity_score": similarity
                }
                all_matches.append((similarity, doc))
    
    # Sort by similarity score (descending)
    all_matches.sort(key=lambda x: x[0], reverse=True)
    
    # Get top results
    results = [doc for _, doc in all_matches[:limit]]
    
    if not results:
        raise HTTPException(
            status_code=404, 
            detail=f"No documents found with building names similar to '{building_name}' (minimum similarity: {min_similarity})"
        )
    
    return {
        "count": len(results),
        "search_query": building_name,
        "min_similarity": min_similarity,
        "documents": results
    }


@app.get("/documents/building-names-like", tags=["Documents"])
async def get_building_names_like(
    pattern: str = Query(..., description="Pattern to match building names (supports wildcards: % for any characters, _ for single character)"),
    limit: int = Query(20, description="Maximum number of unique building names to return")
):
    """
    Get unique building names matching a pattern.
    Useful for autocomplete or finding variations of building names.
    
    Examples:
    - "Juhu%" - finds all building names starting with "Juhu"
    - "%Tower" - finds all building names ending with "Tower"
    - "%Co-op%" - finds all building names containing "Co-op"
    """
    # Convert SQL-like wildcards to regex
    regex_pattern = pattern.replace("%", ".*").replace("_", ".")
    
    # Find all matching documents
    cursor = collection.find({
        "property.building_name": {
            "$regex": regex_pattern,
            "$options": "i"
        }
    })
    
    unique_names = set()
    async for doc in cursor:
        building_name = doc.get("property", {}).get("building_name", "")
        if building_name:
            unique_names.add(building_name)
    
    # Convert to sorted list
    names_list = sorted(list(unique_names))[:limit]
    
    return {
        "count": len(names_list),
        "pattern": pattern,
        "names": names_list
    }


@app.get("/documents/by-building-and-buyer", tags=["Documents"])
async def get_documents_by_building_and_buyer(
    building_name: str = Query(..., description="Building name to search for"),
    buyer_name: str = Query(..., description="Buyer name to search for"),
    building_similarity: float = Query(0.8, description="Minimum similarity score for building name matching (0-1)"),
    buyer_similarity: float = Query(0.8, description="Minimum similarity score for buyer name matching (0-1)"),
    limit: int = Query(50, description="Maximum number of results to return")
):
    """
    Combined search for documents matching both building name and buyer name with fuzzy matching.
    """
    all_matches = []
    
    # Search for documents that have both building name and buyers
    cursor = collection.find({
        "property.building_name": {"$exists": True, "$ne": ""},
        "buyers": {"$exists": True, "$ne": []}
    })
    
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        doc_building_name = doc.get("property", {}).get("building_name", "")
        
        # Check building name similarity
        building_match_score = calculate_name_similarity(building_name, doc_building_name)
        
        if building_match_score >= building_similarity:
            # Check buyer name similarity
            best_buyer_match = None
            best_buyer_score = 0
            
            for buyer in doc.get("buyers", []):
                buyer_name_doc = buyer.get("name", "")
                buyer_match_score = calculate_name_similarity(buyer_name, buyer_name_doc)
                
                if buyer_match_score >= buyer_similarity and buyer_match_score > best_buyer_score:
                    best_buyer_score = buyer_match_score
                    best_buyer_match = {
                        "name": buyer_name_doc,
                        "similarity_score": buyer_match_score
                    }
            
            if best_buyer_match:
                # Calculate combined score (average of building and buyer similarity)
                combined_score = (building_match_score + best_buyer_score) / 2
                
                doc["matches"] = {
                    "building_match": {
                        "name": doc_building_name,
                        "similarity_score": building_match_score
                    },
                    "buyer_match": best_buyer_match,
                    "combined_score": combined_score
                }
                
                all_matches.append((combined_score, doc))
    
    # Sort by combined score (descending)
    all_matches.sort(key=lambda x: x[0], reverse=True)
    
    # Get top results
    results = [doc for _, doc in all_matches[:limit]]
    
    if not results:
        raise HTTPException(
            status_code=404, 
            detail=f"No documents found matching both building '{building_name}' and buyer '{buyer_name}' with specified similarity thresholds"
        )
    
    return {
        "count": len(results),
        "search_building": building_name,
        "search_buyer": buyer_name,
        "building_similarity_threshold": building_similarity,
        "buyer_similarity_threshold": buyer_similarity,
        "documents": results
    }


@app.get("/documents/by-place-id", tags=["Documents"])
async def get_documents_by_place_id(place_id: str):
    """
    Find all documents where location_data.place_id matches the specified place_id.
    Returns the count and matching documents.
    """
    documents = []
    cursor = collection.find({
        "location_data.place_id": place_id
    })

    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        documents.append(doc)

    if not documents:
        raise HTTPException(
            status_code=404,
            detail="No documents found for the given place_id. Ensure that location_data.place_id exists in your documents."
        )

    return {
        "count": len(documents),
        "documents": documents
    }


@app.get("/debug/sample", tags=["Debug"])
async def sample_document():
    """
    Return a sample document to help debug structure.
    """
    doc = await collection.find_one()
    if not doc:
        raise HTTPException(status_code=404, detail="No documents found in the collection")

    doc["_id"] = str(doc["_id"])
    return doc


@app.get("/documents/by-location", tags=["Documents"])
async def get_documents_by_location(
    latitude: float = Query(..., description="Latitude of center point"),
    longitude: float = Query(..., description="Longitude of center point"),
    radius: float = Query(1000, description="Search radius in meters"),
    limit: int = Query(50, description="Max results to return"),
    offset: int = Query(0, description="Number of documents to skip")
):
    """
    Find documents within the radius of the given location.
    Results are sorted by distance (ascending).
    """
    min_lat, max_lat, min_lng, max_lng = bounding_box(latitude, longitude, radius)

    # Step 1: Filter by bounding box
    cursor = collection.find({
        "location_data.latitude": {"$gte": min_lat, "$lte": max_lat},
        "location_data.longitude": {"$gte": min_lng, "$lte": max_lng}
    })

    all_docs = []
    async for doc in cursor:
        loc = doc.get("location_data", {})
        lat2 = loc.get("latitude")
        lng2 = loc.get("longitude")
        if lat2 is None or lng2 is None:
            continue
        distance = haversine(latitude, longitude, lat2, lng2)
        if distance <= radius:
            doc["_id"] = str(doc["_id"])
            doc["distance_meters"] = round(distance, 2)
            all_docs.append(doc)

    # Step 2: Sort by distance
    all_docs.sort(key=lambda d: d["distance_meters"])

    # Step 3: Pagination
    paginated = all_docs[offset:offset + limit]

    if not paginated:
        raise HTTPException(status_code=404, detail="No documents found in the specified radius.")

    return {
        "count": len(all_docs),
        "limit": limit,
        "offset": offset,
        "documents": paginated
    }


# ============= NEW ENDPOINTS FOR HIGH-VALUE DOCUMENTS =============

@app.get("/documents/high-value-2024", tags=["Documents"])
async def get_high_value_documents_2024(
    min_consideration: float = Query(3000000, description="Minimum consideration amount (default: 30 lakh = 3000000)"),
    year: int = Query(2024, description="Registration year (default: 2024)"),
    limit: int = Query(100, description="Maximum number of results to return"),
    offset: int = Query(0, description="Number of documents to skip for pagination"),
    sort_by: str = Query("consideration", description="Sort by: 'consideration' (descending) or 'date' (descending)"),
    include_stats: bool = Query(True, description="Include statistics in response")
):
    """
    Find all documents with consideration amount greater than specified value 
    and registration year matching the specified year.
    
    Default filters:
    - Consideration amount > 30 lakh (3000000)
    - Registration year = 2024
    
    Returns:
    - Count of matching documents
    - Filtered documents with pagination
    - Optional statistics (total consideration, average, min, max)
    """
    
    # Build the query based on your actual field names
    # Using regex to extract year from doc_reg_no field (format: "BOM1-5569-2021")
    query = {
        "consideration_amount": {"$gt": min_consideration},
        "doc_reg_no": {"$regex": f"-{year}$"}  # Matches documents ending with -2024
    }
    
    # Alternative: If you have registered_on field as date
    # query = {
    #     "consideration_amount": {"$gt": min_consideration},
    #     "registered_on": {
    #         "$gte": f"{year}-01-01",
    #         "$lte": f"{year}-12-31"
    #     }
    # }
    
    # Get total count for pagination info
    total_count = await collection.count_documents(query)
    
    # Build sort criteria
    sort_criteria = []
    if sort_by == "consideration":
        sort_criteria = [("consideration_amount", -1)]  # Descending order
    elif sort_by == "date":
        sort_criteria = [("registered_on", -1)]  # Most recent first
    else:
        sort_criteria = [("consideration_amount", -1)]  # Default to consideration
    
    # Fetch documents with pagination
    cursor = collection.find(query).sort(sort_criteria).skip(offset).limit(limit)
    
    documents = []
    total_consideration = 0
    min_consideration_found = float('inf')
    max_consideration_found = 0
    
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        
        # Add formatted consideration amount for readability
        consideration_amt = doc.get("consideration_amount", 0)
        doc["consideration_formatted"] = f"₹{consideration_amt:,.2f}"
        doc["consideration_in_lakhs"] = round(consideration_amt / 100000, 2)
        
        # Extract year from doc_reg_no for display
        reg_no = doc.get("doc_reg_no", "")
        if reg_no:
            parts = reg_no.split("-")
            if len(parts) >= 3:
                doc["registration_year"] = parts[-1]
        
        documents.append(doc)
        
        # Calculate statistics
        if include_stats:
            total_consideration += consideration_amt
            min_consideration_found = min(min_consideration_found, consideration_amt)
            max_consideration_found = max(max_consideration_found, consideration_amt)
    
    if not documents:
        raise HTTPException(
            status_code=404,
            detail=f"No documents found with consideration_amount > ₹{min_consideration:,.0f} and registration year = {year}"
        )
    
    # Prepare response
    response = {
        "total_documents": total_count,
        "returned_documents": len(documents),
        "filters": {
            "min_consideration": min_consideration,
            "min_consideration_formatted": f"₹{min_consideration:,.0f}",
            "min_consideration_in_lakhs": round(min_consideration / 100000, 2),
            "registration_year": year
        },
        "pagination": {
            "limit": limit,
            "offset": offset,
            "has_more": (offset + limit) < total_count
        },
        "documents": documents
    }
    
    # Add statistics if requested
    if include_stats and documents:
        response["statistics"] = {
            "total_consideration": total_consideration,
            "total_consideration_formatted": f"₹{total_consideration:,.2f}",
            "total_consideration_in_crores": round(total_consideration / 10000000, 2),
            "average_consideration": total_consideration / len(documents),
            "average_consideration_formatted": f"₹{(total_consideration / len(documents)):,.2f}",
            "min_consideration": min_consideration_found,
            "min_consideration_formatted": f"₹{min_consideration_found:,.2f}",
            "max_consideration": max_consideration_found,
            "max_consideration_formatted": f"₹{max_consideration_found:,.2f}"
        }
    
    return response


@app.get("/documents/high-value-by-location", tags=["Documents"])
async def get_high_value_documents_by_location(
    latitude: float = Query(..., description="Latitude of center point"),
    longitude: float = Query(..., description="Longitude of center point"),
    radius: float = Query(5000, description="Search radius in meters (default: 5km)"),
    min_consideration: float = Query(3000000, description="Minimum consideration amount (default: 30 lakh)"),
    year: int = Query(2024, description="Registration year (default: 2024)"),
    limit: int = Query(50, description="Maximum number of results to return"),
    offset: int = Query(0, description="Number of documents to skip for pagination")
):
    """
    Find high-value documents (> 30 lakh) from 2024 within a specific location radius.
    Combines location-based search with value and year filters.
    Results are sorted by distance from the specified location.
    """
    
    min_lat, max_lat, min_lng, max_lng = bounding_box(latitude, longitude, radius)
    
    # Combined query with location, consideration, and year filters
    query = {
        "location_data.latitude": {"$gte": min_lat, "$lte": max_lat},
        "location_data.longitude": {"$gte": min_lng, "$lte": max_lng},
        "consideration_amount": {"$gt": min_consideration},
        "doc_reg_no": {"$regex": f"-{year}$"}  # Matches documents ending with -2024
    }
    
    cursor = collection.find(query)
    
    all_docs = []
    total_consideration = 0
    
    async for doc in cursor:
        loc = doc.get("location_data", {})
        lat2 = loc.get("latitude")
        lng2 = loc.get("longitude")
        
        if lat2 is None or lng2 is None:
            continue
            
        distance = haversine(latitude, longitude, lat2, lng2)
        
        if distance <= radius:
            doc["_id"] = str(doc["_id"])
            doc["distance_meters"] = round(distance, 2)
            doc["distance_km"] = round(distance / 1000, 2)
            
            # Add formatted consideration
            consideration_amt = doc.get("consideration_amount", 0)
            doc["consideration_formatted"] = f"₹{consideration_amt:,.2f}"
            doc["consideration_in_lakhs"] = round(consideration_amt / 100000, 2)
            
            # Extract year from doc_reg_no
            reg_no = doc.get("doc_reg_no", "")
            if reg_no:
                parts = reg_no.split("-")
                if len(parts) >= 3:
                    doc["registration_year"] = parts[-1]
            
            all_docs.append(doc)
            total_consideration += consideration_amt
    
    # Sort by distance
    all_docs.sort(key=lambda d: d["distance_meters"])
    
    # Apply pagination
    paginated = all_docs[offset:offset + limit]
    
    if not paginated:
        raise HTTPException(
            status_code=404,
            detail=f"No documents found within {radius}m with consideration_amount > ₹{min_consideration:,.0f} and year = {year}"
        )
    
    return {
        "total_documents": len(all_docs),
        "returned_documents": len(paginated),
        "filters": {
            "location": {
                "latitude": latitude,
                "longitude": longitude,
                "radius_meters": radius
            },
            "min_consideration": min_consideration,
            "min_consideration_formatted": f"₹{min_consideration:,.0f}",
            "registration_year": year
        },
        "pagination": {
            "limit": limit,
            "offset": offset,
            "has_more": (offset + limit) < len(all_docs)
        },
        "statistics": {
            "total_consideration_in_area": total_consideration,
            "total_consideration_formatted": f"₹{total_consideration:,.2f}",
            "total_consideration_in_crores": round(total_consideration / 10000000, 2),
            "average_consideration": total_consideration / len(all_docs) if all_docs else 0,
            "average_consideration_formatted": f"₹{(total_consideration / len(all_docs)):,.2f}" if all_docs else "₹0"
        },
        "documents": paginated
    }


@app.get("/documents/summary-2024", tags=["Documents", "Statistics"])
async def get_documents_summary_2024(
    year: int = Query(2024, description="Year to analyze (default: 2024)"),
    group_by: str = Query("month", description="Group by: 'month', 'quarter', or 'consideration_range'")
):
    """
    Get a summary/analytics of documents for a specific year.
    Provides insights on high-value transactions (> 30 lakh) vs regular transactions.
    """
    
    # Define consideration threshold
    high_value_threshold = 3000000  # 30 lakh
    
    # Queries for different categories - using doc_reg_no field
    query_all = {"doc_reg_no": {"$regex": f"-{year}$"}}
    query_high_value = {
        "doc_reg_no": {"$regex": f"-{year}$"},
        "consideration_amount": {"$gt": high_value_threshold}
    }
    query_regular = {
        "doc_reg_no": {"$regex": f"-{year}$"},
        "consideration_amount": {"$lte": high_value_threshold}
    }
    
    # Get counts
    total_count = await collection.count_documents(query_all)
    high_value_count = await collection.count_documents(query_high_value)
    regular_count = await collection.count_documents(query_regular)
    
    # Calculate aggregates for high-value transactions
    pipeline_high_value = [
        {"$match": query_high_value},
        {
            "$group": {
                "_id": None,
                "total_consideration": {"$sum": "$consideration_amount"},
                "avg_consideration": {"$avg": "$consideration_amount"},
                "min_consideration": {"$min": "$consideration_amount"},
                "max_consideration": {"$max": "$consideration_amount"}
            }
        }
    ]
    
    # Calculate aggregates for regular transactions
    pipeline_regular = [
        {"$match": query_regular},
        {
            "$group": {
                "_id": None,
                "total_consideration": {"$sum": "$consideration_amount"},
                "avg_consideration": {"$avg": "$consideration_amount"},
                "min_consideration": {"$min": "$consideration_amount"},
                "max_consideration": {"$max": "$consideration_amount"}
            }
        }
    ]
    
    high_value_stats = await collection.aggregate(pipeline_high_value).to_list(1)
    regular_stats = await collection.aggregate(pipeline_regular).to_list(1)
    
    # Prepare response
    response = {
        "year": year,
        "summary": {
            "total_documents": total_count,
            "high_value_documents": high_value_count,
            "regular_documents": regular_count,
            "high_value_percentage": round((high_value_count / total_count * 100), 2) if total_count > 0 else 0
        },
        "high_value_transactions": {
            "count": high_value_count,
            "threshold": high_value_threshold,
            "threshold_formatted": f"₹{high_value_threshold:,.0f}",
            "threshold_in_lakhs": high_value_threshold / 100000
        },
        "regular_transactions": {
            "count": regular_count,
            "max_threshold": high_value_threshold,
            "max_threshold_formatted": f"₹{high_value_threshold:,.0f}"
        }
    }
    
    # Add statistics if data exists
    if high_value_stats:
        stats = high_value_stats[0]
        response["high_value_transactions"]["statistics"] = {
            "total_consideration": stats.get("total_consideration", 0),
            "total_consideration_formatted": f"₹{stats.get('total_consideration', 0):,.2f}",
            "total_consideration_in_crores": round(stats.get("total_consideration", 0) / 10000000, 2),
            "average_consideration": stats.get("avg_consideration", 0),
            "average_consideration_formatted": f"₹{stats.get('avg_consideration', 0):,.2f}",
            "min_consideration": stats.get("min_consideration", 0),
            "min_consideration_formatted": f"₹{stats.get('min_consideration', 0):,.2f}",
            "max_consideration": stats.get("max_consideration", 0),
            "max_consideration_formatted": f"₹{stats.get('max_consideration', 0):,.2f}"
        }
    
    if regular_stats:
        stats = regular_stats[0]
        response["regular_transactions"]["statistics"] = {
            "total_consideration": stats.get("total_consideration", 0),
            "total_consideration_formatted": f"₹{stats.get('total_consideration', 0):,.2f}",
            "average_consideration": stats.get("avg_consideration", 0),
            "average_consideration_formatted": f"₹{stats.get('avg_consideration', 0):,.2f}",
            "min_consideration": stats.get("min_consideration", 0),
            "min_consideration_formatted": f"₹{stats.get('min_consideration', 0):,.2f}",
            "max_consideration": stats.get("max_consideration", 0),
            "max_consideration_formatted": f"₹{stats.get('max_consideration', 0):,.2f}"
        }
    
    # Add monthly breakdown if requested and if registered_on field exists
    if group_by == "month":
        monthly_pipeline = [
            {"$match": query_high_value},
            {
                "$group": {
                    "_id": {"$month": "$registered_on"},
                    "count": {"$sum": 1},
                    "total_consideration": {"$sum": "$consideration_amount"},
                    "avg_consideration": {"$avg": "$consideration_amount"}
                }
            },
            {"$sort": {"_id": 1}}
        ]
        
        try:
            monthly_data = await collection.aggregate(monthly_pipeline).to_list(12)
            
            month_names = ["", "January", "February", "March", "April", "May", "June", 
                          "July", "August", "September", "October", "November", "December"]
            
            response["monthly_breakdown"] = [
                {
                    "month": month_names[item["_id"]] if item["_id"] <= 12 else f"Month {item['_id']}",
                    "month_number": item["_id"],
                    "count": item["count"],
                    "total_consideration": item["total_consideration"],
                    "total_consideration_formatted": f"₹{item['total_consideration']:,.2f}",
                    "average_consideration": item["avg_consideration"],
                    "average_consideration_formatted": f"₹{item['avg_consideration']:,.2f}"
                }
                for item in monthly_data
            ]
        except:
            # If registered_on field doesn't exist or isn't a date, skip monthly breakdown
            response["monthly_breakdown_note"] = "Monthly breakdown not available - registered_on field may not exist or may not be a date type"
    
    return response