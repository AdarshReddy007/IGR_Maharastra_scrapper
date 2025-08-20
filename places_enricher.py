import json
import requests
import time
import os
import re
from typing import Dict, List, Optional
from pymongo import MongoClient
from datetime import datetime

class GooglePlacesEnricher:
    def __init__(self, places_api_key: str, gemini_api_key: str = None, mongo_uri: str = None):
        """
        Initialize the Google Places API enricher
        
        Args:
            places_api_key: Your Google Places API key
            gemini_api_key: Your Gemini API key (optional, for fallback)
            mongo_uri: MongoDB connection URI
        """
        self.places_api_key = places_api_key
        self.gemini_api_key = gemini_api_key
        self.places_base_url = "https://maps.googleapis.com/maps/api/place"
        self.gemini_base_url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash-exp:generateContent"
        
        # MongoDB setup
        self.mongo_uri = mongo_uri
        self.client = None
        self.db = None
        self.collection = None
        
        if mongo_uri:
            self.setup_mongodb()
    
    def setup_mongodb(self):
        """
        Setup MongoDB connection
        """
        try:
            self.client = MongoClient(self.mongo_uri)
            self.db = self.client.test
            self.collection = self.db.Scarping_api
            
            # Test connection
            self.client.admin.command('ping')
            print("✅ MongoDB connection successful")
            
        except Exception as e:
            print(f"❌ MongoDB connection failed: {e}")
            self.client = None
            
    def clean_location_string(self, location: str) -> List[str]:
        """
        Clean and create multiple variations of the location string for better matching
        
        Args:
            location: Raw location string
            
        Returns:
            List of cleaned location variations
        """
        variations = []
        
        # Original location
        variations.append(location.strip())
        
        # Extract key components
        building_match = re.search(r'([\w\s]+(?:Apartment|Building|Complex|Tower|Heights|Plaza|Residency))', location, re.IGNORECASE)
        area_match = re.search(r'Village:\s*([^,]+)', location)
        city_match = re.search(r'Taluka:\s*([^,]+)', location)
        pincode_match = re.search(r'Pincode:\s*(\d{6})', location)
        
        # Create simplified variations
        if building_match and area_match:
            variations.append(f"{building_match.group(1).strip()}, {area_match.group(1).strip()}")
        
        if area_match and city_match:
            variations.append(f"{area_match.group(1).strip()}, {city_match.group(1).strip()}")
        
        if area_match and pincode_match:
            variations.append(f"{area_match.group(1).strip()}, {pincode_match.group(1).strip()}")
        
        if building_match and city_match and pincode_match:
            variations.append(f"{building_match.group(1).strip()}, {city_match.group(1).strip()}, {pincode_match.group(1).strip()}")
        
        # Just the area and city
        if area_match and city_match:
            variations.append(f"{area_match.group(1).strip()}, {city_match.group(1).strip()}, Maharashtra, India")
        
        return variations

    def search_place_with_gemini(self, location: str) -> Optional[Dict]:
        """
        Use Gemini API to extract location information as fallback
        
        Args:
            location: Location string to process
            
        Returns:
            Dictionary with location data or None
        """
        if not self.gemini_api_key:
            return None
            
        try:
            time.sleep(1)  # Rate limiting
            
            prompt = f"""
            Extract location information from this address and provide coordinates:
            "{location}"
            
            Please respond in JSON format with:
            {{
                "latitude": <decimal_latitude>,
                "longitude": <decimal_longitude>,
                "place_name": "<simplified_place_name>",
                "formatted_address": "<clean_address>",
                "confidence": "<high/medium/low>"
            }}
            
            If you cannot determine coordinates, return null values.
            """
            
            payload = {
                "contents": [{
                    "parts": [{
                        "text": prompt
                    }]
                }]
            }
            
            response = requests.post(
                f"{self.gemini_base_url}?key={self.gemini_api_key}",
                json=payload,
                headers={"Content-Type": "application/json"}
            )
            
            if response.status_code == 200:
                data = response.json()
                text_response = data['candidates'][0]['content']['parts'][0]['text']
                
                # Extract JSON from response
                json_match = re.search(r'\{.*\}', text_response, re.DOTALL)
                if json_match:
                    gemini_data = json.loads(json_match.group(0))
                    return {
                        'place_id': f"gemini_generated_{hash(location)}",
                        'latitude': gemini_data.get('latitude'),
                        'longitude': gemini_data.get('longitude'),
                        'formatted_address': gemini_data.get('formatted_address'),
                        'name': gemini_data.get('place_name'),
                        'status': 'gemini_generated',
                        'confidence': gemini_data.get('confidence', 'medium')
                    }
            
            return None
            
        except Exception as e:
            print(f"Gemini API error for {location}: {e}")
            return None

    def search_place(self, location: str, delay: float = 0.5) -> Optional[Dict]:
        """
        Search for a place using Google Places API with multiple attempts
        
        Args:
            location: The location string to search for
            delay: Delay between API calls
            
        Returns:
            Dictionary containing place details or None if not found
        """
        variations = self.clean_location_string(location)
        
        for i, variation in enumerate(variations):
            try:
                time.sleep(delay)
                
                print(f"  Attempting variation {i+1}/{len(variations)}: {variation[:80]}...")
                
                # Try different search types
                search_types = [
                    {"endpoint": "textsearch", "params": {"query": variation}},
                    {"endpoint": "findplacefromtext", "params": {"input": variation, "inputtype": "textquery"}},
                ]
                
                for search_type in search_types:
                    url = f"{self.places_base_url}/{search_type['endpoint']}/json"
                    params = {
                        **search_type['params'],
                        'key': self.places_api_key,
                        'fields': 'place_id,geometry,formatted_address,name,types'
                    }
                    
                    response = requests.get(url, params=params)
                    response.raise_for_status()
                    
                    data = response.json()
                    
                    if data['status'] == 'OK' and data.get('results', data.get('candidates', [])):
                        place = data.get('results', data.get('candidates', []))[0]
                        
                        result = {
                            'place_id': place.get('place_id'),
                            'latitude': place['geometry']['location']['lat'],
                            'longitude': place['geometry']['location']['lng'],
                            'formatted_address': place.get('formatted_address'),
                            'name': place.get('name'),
                            'types': place.get('types', []),
                            'status': 'found',
                            'search_variation': variation
                        }
                        
                        print(f"  ✅ Found: {result['name']} at {result['latitude']}, {result['longitude']}")
                        return result
                        
                    elif data['status'] == 'ZERO_RESULTS':
                        continue
                    else:
                        print(f"  API Status: {data['status']}")
                        
            except requests.exceptions.RequestException as e:
                print(f"  API request failed for variation '{variation}': {e}")
                continue
            except Exception as e:
                print(f"  Unexpected error for variation '{variation}': {e}")
                continue
        
        # Try Gemini as fallback
        print("  Trying Gemini API as fallback...")
        gemini_result = self.search_place_with_gemini(location)
        if gemini_result:
            print(f"  ✅ Gemini found: {gemini_result['name']}")
            return gemini_result
        
        print("  ❌ No results found with any method")
        return {
            'place_id': None,
            'latitude': None,
            'longitude': None,
            'formatted_address': None,
            'name': None,
            'types': [],
            'status': 'not_found'
        }

    def save_to_mongodb(self, enriched_data: dict, source_filename: str) -> bool:
        """
        Save enriched data to MongoDB
        
        Args:
            enriched_data: The enriched JSON data
            source_filename: Original filename for reference
            
        Returns:
            True if successful, False otherwise
        """
        if self.collection is None:
            print("❌ MongoDB not connected")
            return False
            
        try:
            # Add metadata
            document = {
                **enriched_data,
                "source_filename": source_filename,
                "enriched_at": datetime.utcnow(),
                "enrichment_status": "completed",
                "has_places_data": bool(enriched_data.get('location_data', {}).get('latitude'))
            }
            
            # Check if document already exists
            existing_doc = self.collection.find_one({"doc_reg_no": enriched_data.get("doc_reg_no")})
            
            if existing_doc:
                # Update existing document
                result = self.collection.update_one(
                    {"doc_reg_no": enriched_data.get("doc_reg_no")},
                    {"$set": document}
                )
                print(f"  📝 Updated existing document: {enriched_data.get('doc_reg_no')}")
                return result.modified_count > 0
            else:
                # Insert new document
                result = self.collection.insert_one(document)
                print(f"  💾 Saved new document: {enriched_data.get('doc_reg_no')}")
                return bool(result.inserted_id)
                
        except Exception as e:
            print(f"❌ MongoDB save failed: {e}")
            return False

    def enrich_json_with_places(self, input_file: str, location_field: str = 'property.location', save_to_file: bool = False, output_file: str = None) -> dict:
        """
        Process JSON file and enrich with Google Places data
        
        Args:
            input_file: Path to input JSON file
            location_field: Field path containing location data
            save_to_file: Whether to save to file (default: False)
            output_file: Output file path (only used if save_to_file=True)
            
        Returns:
            Enriched data dictionary
        """
        try:
            with open(input_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            location_cache = {}
            
            if isinstance(data, list):
                items = data
            elif isinstance(data, dict):
                items = [data]
            else:
                print("Unsupported JSON structure")
                return None
            
            for i, item in enumerate(items):
                location = self._get_nested_field(item, location_field)
                
                if location:
                    if location in location_cache:
                        places_data = location_cache[location]
                    else:
                        print(f"\nProcessing location for {os.path.basename(input_file)}:")
                        print(f"Location: {location}")
                        places_data = self.search_place(location)
                        location_cache[location] = places_data
                    
                    # Add places data to property object
                    if 'property' in item:
                        item['property']['places_data'] = places_data
                        item['property']['latitude'] = places_data['latitude']
                        item['property']['longitude'] = places_data['longitude']
                        item['property']['place_id'] = places_data['place_id']
                        item['property']['formatted_address'] = places_data['formatted_address']
                        item['property']['place_name'] = places_data['name']
                        item['property']['places_status'] = places_data['status']
                        if 'types' in places_data:
                            item['property']['place_types'] = places_data['types']
                        if 'search_variation' in places_data:
                            item['property']['successful_search_query'] = places_data['search_variation']
                    
                    # Add at root level
                    item['location_data'] = places_data
                
                else:
                    print(f"Warning: {location_field} not found in item {i+1}")
            
            # Save to file if requested
            if save_to_file and output_file:
                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
                print(f"✅ File saved to: {output_file}")
            
            # Return the enriched data
            return data if isinstance(data, list) else data
            
        except FileNotFoundError:
            print(f"❌ Error: Input file '{input_file}' not found")
            return None
        except json.JSONDecodeError:
            print(f"❌ Error: Invalid JSON in file '{input_file}'")
            return None
        except Exception as e:
            print(f"❌ Unexpected error: {e}")
            return None

    def _get_nested_field(self, obj: dict, field_path: str) -> Optional[str]:
        """
        Get a nested field from a dictionary using dot notation
        """
        try:
            current = obj
            for part in field_path.split('.'):
                if isinstance(current, dict) and part in current:
                    current = current[part]
                else:
                    return None
            return current if isinstance(current, str) else None
        except Exception:
            return None

    def close_mongodb_connection(self):
        """
        Close MongoDB connection
        """
        if self.client:
            self.client.close()
            print("🔒 MongoDB connection closed")


def process_all_json_files():
    """
    Process all JSON files in the json_output folder and save to MongoDB
    """
    # Configuration
    PLACES_API_KEY = "AIzaSyCPu1U99m3aai53A4sCD2-3do6tK2Ee2KY"
    GEMINI_API_KEY = "AIzaSyCYKYYqEkL4SkUaZgEVRHMFJOoVPBKvIDM"
    MONGO_URI = "mongodb+srv://varshinir:6xTu4HjqF010zk3D@realm.bkeia.mongodb.net/test?retryWrites=true&w=majority"
    INPUT_FOLDER = "json_output"
    LOCATION_FIELD = "property.location"
    
    # Check if API keys are set
    if not PLACES_API_KEY or PLACES_API_KEY == "YOUR_GOOGLE_PLACES_API_KEY":
        print("❌ Please set your Google Places API key")
        return
    
    # Check if input folder exists
    if not os.path.exists(INPUT_FOLDER):
        print(f"❌ Input folder '{INPUT_FOLDER}' not found")
        return
    
    # Get all JSON files in the input folder (exclude places_data.json)
    json_files = [f for f in os.listdir(INPUT_FOLDER) 
                  if f.endswith('.json') 
                  and not f.startswith('enriched_') 
                  and f != 'places_data.json']
    
    if not json_files:
        print(f"❌ No JSON files found in '{INPUT_FOLDER}' folder")
        return
    
    print(f"🔍 Found {len(json_files)} JSON files to process:")
    for i, filename in enumerate(json_files, 1):
        print(f"  {i}. {filename}")
    
    # Initialize the enricher with MongoDB
    enricher = GooglePlacesEnricher(PLACES_API_KEY, GEMINI_API_KEY, MONGO_URI)
    
    if enricher.client is None:
        print("❌ Failed to connect to MongoDB. Exiting.")
        return
    
    # Process each file
    successful_files = []
    failed_files = []
    mongodb_saves = 0
    
    try:
        for i, filename in enumerate(json_files, 1):
            print(f"\n{'='*60}")
            print(f"🚀 Processing file {i}/{len(json_files)}: {filename}")
            print(f"{'='*60}")
            
            input_file = os.path.join(INPUT_FOLDER, filename)
            
            try:
                # Process the file and get enriched data
                enriched_data = enricher.enrich_json_with_places(input_file, LOCATION_FIELD)
                
                if enriched_data:
                    # Handle both single dict and list of dicts
                    if isinstance(enriched_data, list):
                        for item in enriched_data:
                            if enricher.save_to_mongodb(item, filename):
                                mongodb_saves += 1
                    else:
                        if enricher.save_to_mongodb(enriched_data, filename):
                            mongodb_saves += 1
                    
                    successful_files.append(filename)
                    print(f"✅ Successfully processed and saved: {filename}")
                else:
                    failed_files.append(filename)
                    print(f"❌ Failed to process: {filename}")
                    
            except Exception as e:
                failed_files.append(filename)
                print(f"❌ Failed to process {filename}: {e}")
        
        # Final summary
        print(f"\n{'='*60}")
        print("📊 PROCESSING SUMMARY")
        print(f"{'='*60}")
        print(f"📁 Files processed: {len(successful_files)}/{len(json_files)}")
        print(f"💾 Documents saved to MongoDB: {mongodb_saves}")
        print(f"❌ Failed files: {len(failed_files)}")
        print(f"🏗️ Database: test")
        print(f"📋 Collection: Scarping_api")
        
        if successful_files:
            print(f"\n✅ Successfully processed files:")
            for filename in successful_files:
                print(f"  - {filename}")
        
        if failed_files:
            print(f"\n❌ Failed files:")
            for filename in failed_files:
                print(f"  - {filename}")
        
        print(f"\n🎉 Batch processing complete!")
        
    finally:
        # Close MongoDB connection
        enricher.close_mongodb_connection()


def main():
    """
    Main function with options for MongoDB or file processing
    """
    import sys
    
    if len(sys.argv) > 1 and sys.argv[1] == "--file":
        # File processing mode
        PLACES_API_KEY = "AIzaSyCPu1U99m3aai53A4sCD2-3do6tK2Ee2KY"
        GEMINI_API_KEY = "AIzaSyCYKYYqEkL4SkUaZgEVRHMFJOoVPBKvIDM"
        INPUT_FILE = "json_output/BD19-12918-2021.json"
        OUTPUT_FILE = "json_output/enriched_output.json"
        LOCATION_FIELD = "property.location"
        
        enricher = GooglePlacesEnricher(PLACES_API_KEY, GEMINI_API_KEY)
        enricher.enrich_json_with_places(INPUT_FILE, LOCATION_FIELD, save_to_file=True, output_file=OUTPUT_FILE)
    else:
        # MongoDB processing (default)
        process_all_json_files()


if __name__ == "__main__":
    main()