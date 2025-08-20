import os
import json
import re
from pathlib import Path
import google.generativeai as genai

# --- Configuration ---
# IMPORTANT: For production, load your API key from environment variables
# e.g., os.getenv("GEMINI_API_KEY")
genai.configure(api_key="AIzaSyABuCaClZWGKf3IiokwM_NJBJEtdMPjbAo")

# Model Configuration
MODEL_CONFIG = {
    "temperature": 0.1, # Keep low for factual extraction
    "top_p": 1,
    "top_k": 32,
    "max_output_tokens": 4096,
}

# Initialize the Gemini model (once)
model = genai.GenerativeModel(
    model_name="gemini-2.5-flash",
    generation_config=MODEL_CONFIG
)

# --- Helper Functions ---

def prepare_image_for_gemini(image_path: str) -> list:
    img = Path(image_path)
    if not img.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")
    # Assuming the input image is always PNG for simplicity, adjust if other formats are expected
    return [{"mime_type": "image/jpeg", "data": img.read_bytes()}]

def get_gemini_structured_output(image_path: str, system_prompt: str, user_prompt: str) -> tuple:
    image_info = prepare_image_for_gemini(image_path)
    input_prompt = [system_prompt, image_info[0], user_prompt]

    response = model.generate_content(input_prompt)

    input_tokens = response.usage_metadata.prompt_token_count
    output_tokens = response.usage_metadata.candidates_token_count

    return response.text, input_tokens, output_tokens

def clean_and_convert_data(data: dict) -> dict:
    cleaned_data = data.copy()

    # Helper for safe float conversion
    def safe_float(value):
        try:
            # Remove commas, then convert
            return float(str(value).replace(',', ''))
        except (ValueError, TypeError):
            return 0.0

    # Helper for safe int conversion
    def safe_int(value):
        try:
            # Remove commas and take integer part if float
            return int(str(value).replace(',', '').split('.')[0])
        except (ValueError, TypeError):
            return 0

    # Helper for date conversion (DD-MM-YYYY or DD/MM/YYYY to YYYY-MM-DD)
    def convert_date_format(date_str):
        if not date_str:
            return ""
        # Regex to match DD-MM-YYYY or DD/MM/YYYY
        match = re.match(r'(\d{2})[/-](\d{2})[/-](\d{4})', date_str)
        if match:
            day, month, year = match.groups()
            return f"{year}-{month}-{day}"
        return date_str # Return as is if format doesn't match

    # Top-level fields
    cleaned_data["consideration_amount"] = safe_float(cleaned_data.get("consideration_amount"))
    cleaned_data["market_value"] = safe_float(cleaned_data.get("market_value"))
    cleaned_data["stamp_duty"] = safe_float(cleaned_data.get("stamp_duty"))
    cleaned_data["registration_fee"] = safe_float(cleaned_data.get("registration_fee"))
    cleaned_data["executed_on"] = convert_date_format(cleaned_data.get("executed_on"))
    cleaned_data["registered_on"] = convert_date_format(cleaned_data.get("registered_on"))

    # Property fields
    if "property" in cleaned_data and isinstance(cleaned_data["property"], dict):
        prop = cleaned_data["property"]
        prop["area_sq_meters"] = safe_float(prop.get("area_sq_meters"))
        # Ensure amenities is a list
        if not isinstance(prop.get("amenities"), list):
            prop["amenities"] = [prop["amenities"]] if prop.get("amenities") else []
        prop["amenities"] = [item for item in prop["amenities"] if item] # Remove empty strings from list

    # Seller fields
    if "seller" in cleaned_data and isinstance(cleaned_data["seller"], dict):
        seller = cleaned_data["seller"]
        seller["age"] = safe_int(seller.get("age"))
        # Normalize gender
        if seller.get("gender"):
            seller["gender"] = seller["gender"].capitalize()
            if seller["gender"] not in ["Male", "Female", "Other"]: # Add other valid genders if needed
                seller["gender"] = "" # Clear if unrecognized

    # Buyers fields (handle as a list of dictionaries)
    if "buyers" in cleaned_data and isinstance(cleaned_data["buyers"], list):
        cleaned_buyers = []
        for buyer in cleaned_data["buyers"]:
            if isinstance(buyer, dict):
                buyer["age"] = safe_int(buyer.get("age"))
                if buyer.get("gender"):
                    buyer["gender"] = buyer["gender"].capitalize()
                    if buyer["gender"] not in ["Male", "Female", "Other"]:
                        buyer["gender"] = ""
                # Only add buyer if name is not empty
                if buyer.get("name"):
                    cleaned_buyers.append(buyer)
        cleaned_data["buyers"] = cleaned_buyers
    else:
        cleaned_data["buyers"] = [] # Ensure it's an empty list if not parsed correctly

    return cleaned_data

# --- Main Function for Document Extraction ---

def extract_and_translate_document_data(image_path: str, output_folder: str = "json_output") -> dict:
    # System prompt for structured extraction and translation
    system_prompt = (
        "You are an expert document processing AI. Your task is to extract specific information "
        "from a scanned image of a property registration document, translate all extracted text "
        "from Marathi/Hindi to English, and format the output as a JSON object. "
        "Ensure all numerical values are parsed as numbers (integers or floats) and dates are in 'YYYY-MM-DD' format. "
        "If a field is not found, it should be an empty string for text fields, 0 for numerical fields, or an empty array for list fields. "
        "Do not include any additional text or explanation outside the JSON object."
    )

    # User prompt defining the schema and guiding extraction
    user_prompt = """
    Extract the following details from the image, translate them to English, and provide the output in JSON format.

    {
      "document_type": "Extract the 'Document Type' (दस्तऐवज प्रकार).",
      "registration_number": "Extract the 'Serial No, Volume & Page' (अनुक्रमांक, खंड व पृष्ठ).",
      "doc_reg_no": "Extract the 'Doc. Reg. No.'.",
      "executed_on": "Extract the 'Date of Execution' (दस्तऐवज करून दिल्याची दिनांक) in YYYY-MM-DD format.",
      "registered_on": "Extract the 'Date of Registration' (नोंदणीची दिनांक) in YYYY-MM-DD format.",
      "consideration_amount": "Extract the 'Consideration' (मोबदला) as a number.",
      "market_value": "Extract the 'Market Value' (बाजारभाव) as a number.",
      "stamp_duty": "Extract the 'Stamp Duty' (बाजारभागाप्रमाणे मुद्रांक शुल्क) as a number.",
      "registration_fee": "Extract the 'Registration Fee' (बाजारभागाप्रमाणे नोंदणी शुल्क) as a number.",
      "property": {
        "flat_number": "From the property description (भूमापन, पोटहिस्सा व घरक्रमांक), extract the 'Flat Number' (सदनिका नं).",
        "floor": "From the property description, extract the 'Floor' (माळा नं).",
        "wing": "From the property description, identify if a 'Wing' is mentioned. If not, leave empty.",
        "building_name": "From the property description, extract the 'Building Name' (इमारतीचे नाव).",
        "cts_number": "From the property description, extract the 'CTS Number' if explicitly mentioned. If not, leave empty.",
        "location": "From the property description, extract the 'Location' (e.g., street, area, city, pincode).",
        "amenities": "From the property description, extract any mentioned 'Amenities' as a list of strings. If none, an empty array.",
        "area_sq_meters": "Extract the 'Area' (क्षेत्रफळ) in square meters (चौ.मीटर) as a number. Prioritize the value from section (5)."
      },
      "seller": {
        "name": "From section (7) 'Party executing/writing the document', extract the 'Name' (नाव).",
        "age": "From section (7), extract the 'Age' (वय) as a number.",
        "gender": "From section (7), extract the 'Gender' (पुरुष/स्त्री) as 'Male' or 'Female'.",
        "address": "From section (7), extract the 'Address' (पत्ता)."
      },
      "buyers": [
        {
          "name": "From section (8) 'Party receiving the document', extract the 'Name' (नाव) for the first buyer.",
          "age": "From section (8), extract the 'Age' (वय) for the first buyer as a number.",
          "gender": "From section (8), extract the 'Gender' (पुरुष/स्त्री) for the first buyer as 'Male' or 'Female'.",
          "address": "From section (8), extract the 'Address' (पत्ता) for the first buyer."
        },
        {
          "name": "If a second buyer is present in section (8), extract their 'Name' (नाव). Otherwise, leave empty.",
          "age": "If a second buyer is present in section (8), extract their 'Age' (वय) as a number. Otherwise, 0.",
          "gender": "If a second buyer is present in section (8), extract their 'Gender' (पुरुष/स्त्री) as 'Male' or 'Female'. Otherwise, leave empty.",
          "address": "If a second buyer is present in section (8), extract their 'Address' (पत्ता). Otherwise, leave empty."
        }
      ],
      "valuation_notes": "Extract the 'Remarks' (शेरा)."
    }

    If any specific sub-field (like flat_number, age, etc.) within a nested object (property, seller, buyers) is not found, use an empty string for text, 0 for numbers, or an empty array for lists.
    """

    try:
        raw_response_text, input_tokens, output_tokens = get_gemini_structured_output(
            image_path, system_prompt, user_prompt
        )

        # Attempt to extract JSON from the response text
        # Gemini sometimes wraps JSON in markdown code blocks
        json_match = re.search(r'```json\n(\{.*\})\n```', raw_response_text, re.DOTALL)
        if not json_match:
            json_match = re.search(r'(\{.*\})', raw_response_text, re.DOTALL) # Fallback if no markdown
        
        if not json_match:
            raise ValueError("Gemini response did not contain a valid JSON object.")
        
        extracted_data = json.loads(json_match.group(1))
        
        # Clean and convert data types
        cleaned_data = clean_and_convert_data(extracted_data)

        # Get doc_reg_no for filename
        doc_reg_no = cleaned_data.get("doc_reg_no")
        if not doc_reg_no:
            raise ValueError("Could not extract 'doc_reg_no' for filename. Cannot save file.")

        # Sanitize doc_reg_no for filename (remove invalid characters if any)
        sanitized_doc_reg_no = re.sub(r'[\\/:*?"<>|]', '_', doc_reg_no)
        
        # Create the output folder if it doesn't exist
        os.makedirs(output_folder, exist_ok=True)
        
        # Construct the full output file path
        output_filepath = os.path.join(output_folder, f"{sanitized_doc_reg_no}.json")
        
        # Save the cleaned data to a JSON file
        with open(output_filepath, 'w', encoding='utf-8') as f:
            json.dump(cleaned_data, f, indent=2, ensure_ascii=False)

        return {
            "extracted_data": cleaned_data,
            "tokens": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens
            },
            "output_file": output_filepath,
            "message": f"Data extracted and saved to {output_filepath}"
        }

    except FileNotFoundError as e:
        print(f"Error: {e}")
        return {"error": str(e)}
    except json.JSONDecodeError as e:
        print(f"JSON parsing error: {e}")
        print(f"Raw response from Gemini: \n{raw_response_text}")
        return {"error": f"Failed to parse JSON from Gemini response: {e}"}
    except ValueError as e:
        print(f"Data extraction/validation error: {e}")
        print(f"Raw response from Gemini: \n{raw_response_text}")
        return {"error": str(e)}
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        return {"error": str(e)}

# --- Example Usage ---
if __name__ == '__main__':
    # Ensure you have the image saved as 'property_document.png' or similar
    # in the same directory as this script.
    image_to_process = "downloads/MDMyMjAwMDAwMDAwMTI0Nzc5MDAwMDAxODU0MjAyNUlT.jpg" # Replace with your actual image file name
    output_directory = "json_output" # The folder where the JSON will be saved

    if not Path(image_to_process).exists():
        print(f"Error: Image file '{image_to_process}' not found.")
        print("Please save the provided image as 'property_document.png' in the same directory.")
        exit()

    print(f"Starting extraction for: {image_to_process}")
    result = extract_and_translate_document_data(image_to_process, output_directory)

    if "error" in result:
        print(f"Extraction failed: {result['error']}")
    else:
        print("\n--- Extraction Successful ---")
        print(f"Output File: {result['output_file']}")
        print(f"Extracted Data (first 500 chars): {json.dumps(result['extracted_data'], indent=2, ensure_ascii=False)[:500]}...")
        print(f"Input Tokens: {result['tokens']['input_tokens']}")
        print(f"Output Tokens: {result['tokens']['output_tokens']}")
        print(f"\nFull extracted data saved to {result['output_file']}")