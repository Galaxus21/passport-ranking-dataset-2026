import json
import os
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------
OUTPUT_DIR = 'passport_data'
COUNTRY_MAPPING_FILE = 'country_mapping.json'

BASE_API = 'https://api.henleypassportindex.com/api/v3/countries'
DEST_API = 'https://api.henleypassportindex.com/api/v3/visa-single/{code}'

HEADERS = {
    'accept': 'application/json, text/plain, */*',
    'accept-language': 'en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7',
    'dnt': '1',
    'origin': 'https://www.henleyglobal.com',
    'referer': 'https://www.henleyglobal.com/',
    'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36'
}

# -----------------------------------------------------------------------------
# Helper Functions
# -----------------------------------------------------------------------------
def fetch_json(url, retries=3):
    """Fetches JSON from the API with retry logic and rate-limit handling."""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:  # Too Many Requests
                wait = 2 ** (attempt + 2)
                print(f"Rate limited on {url}, waiting {wait}s...")
                time.sleep(wait)
            elif attempt == retries - 1:
                print(f"HTTP Error {e.code} for {url}: {e}")
                return None
        except Exception as e:
            if attempt == retries - 1:
                print(f"Error for {url}: {e}")
                return None
            time.sleep(2 ** attempt)
    return None

def fetch_destination_details(code):
    """Fetches the detailed visa requirements for a specific passport."""
    url = DEST_API.format(code=code)
    return fetch_json(url)

# -----------------------------------------------------------------------------
# Main Pipeline
# -----------------------------------------------------------------------------
def main():
    print("=" * 60)
    print("Henley Passport Index Scraper")
    print("=" * 60)
    
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    # 1. Fetch the base list of all countries and global rankings
    print("\n1. Fetching base country list and rankings...")
    base_data = fetch_json(BASE_API)
    if not base_data or 'countries' not in base_data:
        print("Failed to fetch base country list. Exiting.")
        return
        
    countries = [c for c in base_data['countries'] if c.get('has_data')]
    print(f"-> Found {len(countries)} passports with data.")
    
    # 2. Fetch destination breakdown for each passport in parallel
    print("\n2. Fetching destination breakdowns (this may take a moment)...")
    destinations_map = {}
    
    def process_country(country_obj):
        code = country_obj['code']
        data = fetch_destination_details(code)
        return code, country_obj, data
        
    fetched_count = 0
    api_results = {}
    
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(process_country, c): c for c in countries}
        for future in as_completed(futures):
            code, country_obj, dest_data = future.result()
            fetched_count += 1
            
            if dest_data:
                api_results[code] = (country_obj, dest_data)
                vf = len(dest_data.get('visa_free_access', []))
                voa = len(dest_data.get('visa_on_arrival', []))
                print(f"  [{fetched_count:3d}/{len(countries)}] {country_obj['country']:<35} (VF: {vf:3d}, VOA: {voa:3d})")
            else:
                print(f"  [{fetched_count:3d}/{len(countries)}] FAILED: {country_obj['country']}")

    # 3. Process, Flatten, and Extract Global Mapping
    print("\n3. Processing and compressing data...")
    global_country_mapping = {}
    
    def flatten_destinations(dest_array):
        """Extracts the names to the global mapping and returns a flat array of codes."""
        flat_list = []
        for item in dest_array:
            if isinstance(item, dict) and 'code' in item:
                global_country_mapping[item['code']] = item['name']
                flat_list.append(item['code'])
            elif isinstance(item, str):
                flat_list.append(item)
        return flat_list

    processed_count = 0
    for code, (country_obj, dest_data) in api_results.items():
        # Flatten arrays
        vf_list = flatten_destinations(dest_data.get('visa_free_access', []))
        voa_list = flatten_destinations(dest_data.get('visa_on_arrival', []))
        eta_list = flatten_destinations(dest_data.get('electronic_travel_authorisation', []))
        ev_list = flatten_destinations(dest_data.get('visa_online', []))
        vr_list = flatten_destinations(dest_data.get('visa_required', []))
        
        # Calculate Henley mobility score (VF + VOA + ETA)
        mobility_score = len(vf_list) + len(voa_list) + len(eta_list)
        
        # Get Rank
        try:
            rank = country_obj['data']['2026']['rank']
        except KeyError:
            rank = 0
            
        # Build optimized passport JSON
        passport_json = {
            "country_code": code,
            "country": country_obj.get('country'),
            "rank": rank,
            "global_rank": rank,
            "mobility_score": mobility_score,
            "visa_summary": {
                "visa_free": len(vf_list),
                "visa_on_arrival": len(voa_list),
                "eta": len(eta_list),
                "e_visa": len(ev_list)
            },
            "visa_free_destinations": vf_list,
            "visa_on_arrival_destinations": voa_list,
            "eta_destinations": eta_list,
            "evisa_destinations": ev_list,
            "visa_required_destinations": vr_list
        }
        
        filepath = os.path.join(OUTPUT_DIR, f"{country_obj.get('country').replace(' ', '_')}.json")
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(passport_json, f, indent=2, ensure_ascii=False)
            
        processed_count += 1

    # Write global mapping
    with open(COUNTRY_MAPPING_FILE, 'w', encoding='utf-8') as f:
        json.dump(global_country_mapping, f, indent=2, ensure_ascii=False)

    print(f"-> Generated {processed_count} highly compressed passport JSONs in './{OUTPUT_DIR}/'")
    print(f"-> Extracted {len(global_country_mapping)} global country mappings to '{COUNTRY_MAPPING_FILE}'")
    print("\n✓ Scraping and data processing complete!")

if __name__ == '__main__':
    main()
