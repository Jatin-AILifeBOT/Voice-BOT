from builtins import print,len,str,Exception,ValueError
import os
import json
import base64
import asyncio
import re
from fastapi import FastAPI, WebSocket, Request
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.websockets import WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from twilio.twiml.voice_response import VoiceResponse, Connect
from twilio.rest import Client
from dotenv import load_dotenv
import uvicorn
import azure.cognitiveservices.speech as speechsdk
import threading
import time
import concurrent.futures
import aiohttp
import audioop
from collections import deque
from system_prompt import system_message
import urllib.request
import urllib.parse

load_dotenv()

# Azure OpenAI Configuration
AZURE_OPENAI_API_KEY = os.getenv('AZURE_OPENAI_API_KEY')
AZURE_OPENAI_ENDPOINT = os.getenv('AZURE_OPENAI_ENDPOINT')
OPENAI_API_VERSION = os.getenv('OPENAI_API_VERSION')
AZURE_OPENAI_DEPLOYMENT = os.getenv('AZURE_OPENAI_DEPLOYMENT', 'gpt-4o')

# Azure Speech Configuration
AZURE_SPEECH_KEY = os.getenv('AZURE_SPEECH_KEY')
AZURE_SPEECH_REGION = os.getenv('AZURE_SPEECH_REGION')

# Twilio Configuration
TWILIO_ACCOUNT_SID = os.getenv('TWILIO_ACCOUNT_SID')
TWILIO_AUTH_TOKEN = os.getenv('TWILIO_AUTH_TOKEN')
TWILIO_PHONE_NUMBER = os.getenv('TWILIO_PHONE_NUMBER')
WEBHOOK_BASE_URL = os.getenv('WEBHOOK_BASE_URL')
STARTUP_CALL_NUMBER = os.getenv('STARTUP_CALL_NUMBER')

SYSTEM_MESSAGE = system_message

# Dr. Batra's API Configuration
DR_BATRA_HEADERS = {
    'DrBatras_Key': 'bdd4161816afde635b8882177b8ba534',
    'Content-Type': 'application/json'
}

LATLONG_CLIENT_ID = 'f429331356e3790e54627bf4f7017e5dfb7d361eb73038bd57bd052803a18504'
LATLONG_SECRET_ID = '778b581430970b29a147baf98be959a79918d783ca09918d33cf2bc00759f9cb'

# HTTP Session Manager for Azure OpenAI calls
class HTTPSessionManager:
    def __init__(self):
        self._session = None
        
    async def get_session(self):
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(
                limit=100,
                limit_per_host=30,
                keepalive_timeout=30,
                enable_cleanup_closed=True,
                ttl_dns_cache=300
            )
            timeout = aiohttp.ClientTimeout(
                total=30,
                connect=10,
                sock_read=10
            )
            self._session = aiohttp.ClientSession(
                connector=connector, 
                timeout=timeout
            )
        return self._session
    
    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()

http_manager = HTTPSessionManager()

# Response Cache for TTS
class ResponseCache:
    def __init__(self, max_size=100):
        self.cache = {}
        self.access_order = deque()
        self.max_size = max_size
    
    def get(self, key):
        if key in self.cache:
            self.access_order.remove(key)
            self.access_order.append(key)
            return self.cache[key]
        return None
    
    def set(self, key, value):
        if key in self.cache:
            self.access_order.remove(key)
        elif len(self.cache) >= self.max_size:
            lru_key = self.access_order.popleft()
            del self.cache[lru_key]
        
        self.cache[key] = value
        self.access_order.append(key)

response_cache = ResponseCache()


# Helper functions for API calls
def make_post_request(url, data=None, headers=None):
    """Make synchronous POST request using urllib."""
    if data:
        # Check if data is form data for OAuth token request
        if isinstance(data, dict) and 'grant_type' in data:
            # This is form data for OAuth token request
            data = urllib.parse.urlencode(data).encode('utf-8')
            if headers is None:
                headers = {}
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        else:
            # Regular JSON data
            data = json.dumps(data).encode('utf-8')
            if headers is None:
                headers = {}
            headers['Content-Type'] = 'application/json'
    
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req) as response:
        return json.loads(response.read().decode('utf-8'))

def make_get_request(url, headers=None):
    """Make synchronous GET request using urllib."""
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req) as response:
        return json.loads(response.read().decode('utf-8'))

# Async wrappers for API functions
async def async_make_post_request(url, data=None, headers=None):
    """Async wrapper for POST requests."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, make_post_request, url, data, headers)

async def async_make_get_request(url, headers=None):
    """Async wrapper for GET requests."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, make_get_request, url, headers)

# Dr. Batra's API Functions
async def save_lead(name, mobile, email='', city='', clinic='', ailment='', pageurl='Voice Ignited Wings', source='5075', publisher='Voice Ignited Wings', lead_id='0', remark=''):
    """Save a new lead to Dr. Batra's system.
    
    Returns:
    {
        "Code": "200",
        "Status": "True", 
        "Message": "Data Saved Sucessfully",
        "LeadID": "315361"
    }
    """
    url = 'https://app.drbatras.com:11088/ChatBot/Api/ChatVoiceLeadDetail'
    payload = {
        "Name": name,
        "Email": email,
        "Mobile": mobile,
        "City": city,
        "Clinic": clinic,
        "Ailment": ailment,
        "Pageurl": pageurl,
        "Source": source,
        "Publisher": publisher,
        "LeadID": lead_id,
        "Remark": remark
    }
    
    print(f"📤 save_lead payload: {payload}")
    result = await async_make_post_request(url, payload, DR_BATRA_HEADERS)
    print(f"📥 save_lead response: {result}")
    return result

async def get_ailments(clinic_id='0-C'):
    """Get list of available ailments.
    
    Returns:
    {
        "Code": 200,
        "Status": true,
        "Message": "sucess",
        "data": [
            {
                "AilmentID": "2",
                "AilmentName": "ACNE",
                "CType": "C"
            },
            {
                "AilmentID": "1",
                "AilmentName": "HAIR LOSS",
                "CType": "C"
            }
            // ... more ailments
        ]
    }
    """
    url = 'https://app.drbatras.com:11088/ChatBot/Api/ChatBotGetAilmentlist'
    payload = {"ClinicID": clinic_id}
    
    print(f"📤 get_ailments payload: {payload}")
    result = await async_make_post_request(url, payload, DR_BATRA_HEADERS)
    print(f"📥 get_ailments response: Found {len(result.get('data', []))} ailments")
    return result

async def get_states():
    """Get list of states.
    
    Returns:
    {
        "Code": 200,
        "Status": true,
        "Message": "sucess",
        "data": [
            {
                "StateID": "21",
                "StateName": "MAHARASHTRA",
                "IsVisible": null
            },
            {
                "StateID": "10",
                "StateName": "DELHI",
                "IsVisible": null
            }
            // ... more states
        ]
    }
    """
    url = 'https://app.drbatras.com:11088/ChatBot/Api/ChatBotGetStatelist'
    payload = {}  # Blank payload as specified
    
    print(f"📤 get_states payload: {payload}")
    result = await async_make_post_request(url, payload, DR_BATRA_HEADERS)
    print(f"📥 get_states response: Found {len(result.get('data', []))} states")
    return result

async def get_cities(state_id):
    """Get list of cities for a given StateID.
    
    Args:
        state_id: StateID from get_states response (e.g., "21" for MAHARASHTRA)
    
    Returns:
    {
        "Code": 200,
        "Status": true,
        "Message": "sucess",
        "data": [
            {
                "CityID": "35-C",
                "CityName": "MUMBAI"
            },
            {
                "CityID": "37-C",
                "CityName": "NAGPUR"
            }
            // ... more cities
        ]
    }
    """
    url = 'https://app.drbatras.com:11088/ChatBot/Api/ChatBotGetCitylist'
    payload = {"StateID": state_id}
    
    print(f"📤 get_cities payload: {payload}")
    result = await async_make_post_request(url, payload, DR_BATRA_HEADERS)
    print(f"📥 get_cities response: Found {len(result.get('data', []))} cities for StateID {state_id}")
    return result

async def get_clinics(city_id):
    """Get list of clinics available in a given CityID.
    
    Args:
        city_id: CityID from get_cities response (e.g., "35-C" for MUMBAI)
    
    Returns:
    {
        "Code": 200,
        "Status": true,
        "Message": "sucess",
        "data": [
            {
                "ID": "6-C",
                "ClinicName": "BORIVALI",
                "C_Type": "C",
                "CityID": "35",
                "ClinicID": "6"
            },
            {
                "ID": "212-C",
                "ClinicName": "VIRAR",
                "C_Type": "C",
                "CityID": "35",
                "ClinicID": "212"
            }
            // ... more clinics
        ]
    }
    """
    url = 'https://app.drbatras.com:11088/ChatBot/Api/ChatBotGetCliniclist'
    payload = {"CityID": city_id}
    
    print(f"📤 get_clinics payload: {payload}")
    result = await async_make_post_request(url, payload, DR_BATRA_HEADERS)
    print(f"📥 get_clinics response: Found {len(result.get('data', []))} clinics for CityID {city_id}")
    return result

async def get_appointment_times(appointment_date, clinic_id):
    """Get available and booked time slots for a clinic on a given date.
    
    Args:
        appointment_date: Date in YYYY-MM-DD format (e.g., "2023-12-22")
        clinic_id: ClinicID from get_clinics response (e.g., "6-C")
    
    Returns:
    {
        "Code": 200,
        "Status": true,
        "Message": "sucess",
        "data": [
            {
                "TimeRange": "12:00PM-1:00PM",
                "IsBooked": "False",
                "DoctorID": "9822",
                "Company": "Homeopathy",
                "AppsStartTime": "12:00PM",
                "AppsEndTime": "1:00PM",
                "CompanyID": "1"
            }
            // ... more time slots
        ]
    }
    
    Note: 
    - IsBooked "True" = slot already taken
    - IsBooked "False" = slot available for booking
    - Maximum 7 days advance booking allowed
    - Use TimeRange + DoctorID for appointment booking
    """
    url = 'https://app.drbatras.com:11088/ChatBot/Api/ChatBotGetClinicTime'
    payload = {"AppointmentDate": appointment_date, "ClinicID": clinic_id}
    
    print(f"📤 get_appointment_times payload: {payload}")
    result = await async_make_post_request(url, payload, DR_BATRA_HEADERS)
    
    if result.get('data'):
        available_slots = [slot for slot in result['data'] if slot.get('IsBooked') == 'False']
        booked_slots = [slot for slot in result['data'] if slot.get('IsBooked') == 'True']
        print(f"📥 get_appointment_times response: {len(available_slots)} available, {len(booked_slots)} booked slots for {appointment_date} at clinic {clinic_id}")
    else:
        print(f"📥 get_appointment_times response: No slots data received for {appointment_date} at clinic {clinic_id}")
    
    return result

async def book_appointment(lead_id, clinic_id, city, appointment_date, appointment_time, doctor_id, title='1', first_name='', last_name='.', sex='1', mobile='', source='4475', email_id='', ailment='1', age='0', amount='0', city_name='0', clinic_name='0', remarks='0'):
    """Book an appointment for a patient in the selected clinic and time slot.
    
    Args:
        lead_id: LeadID from save_lead API (e.g., "203966")
        clinic_id: ClinicID from get_clinics API (e.g., "13-C")
        city: CityID from get_cities API (e.g., "35-C")
        appointment_date: Date in YYYY-MM-DD format (e.g., "2023-01-04")
        appointment_time: TimeRange from get_appointment_times (e.g., "12:30PM- 1:00PM")
        doctor_id: DoctorId from get_appointment_times (e.g., "6061")
        
    Returns:
    {
        "Code": 200,
        "Status": true,
        "Message": "sucess",
        "EnquiryID": "110008107659",
        "data": "Appointment Generate Sucessfully"
    }
    
    Note: Use EnquiryID from response for send_payment_link API
    
    Rules:
    - Must ensure slot IsBooked = False before booking
    - Appointment cannot be booked beyond 7 days from today
    - Source "4475" is for voice call bookings
    """
    url = 'https://app.drbatras.com:11088/ChatBot/Api/ChatBotVoiceSaveAppointment'
    payload = {
        "LeadID": lead_id,
        "Title": title,
        "FirstName": first_name,
        "LastName": last_name,
        "Sex": sex,
        "Mobile": mobile,
        "ClinicID": clinic_id,
        "Source": source,
        "AppointmentDate": appointment_date,
        "AppointmentTime": appointment_time,
        "DoctorId": doctor_id,
        "EmailId": email_id,
        "City": city,
        "Ailment": ailment,
        "Age": age,
        "Amount": amount,
        "CityName": city_name,
        "ClinicName": clinic_name,
        "Remarks": remarks
    }
    
    print(f"📤 book_appointment payload: {payload}")
    result = await async_make_post_request(url, payload, DR_BATRA_HEADERS)
    print(f"📥 book_appointment response: {result}")
    return result

async def send_payment_link(enquiry_id):
    """Send WhatsApp payment link to the patient after successful appointment booking.
    
    Args:
        enquiry_id: EnquiryId from book_appointment API response (e.g., "110008107659")
    
    Returns:
    {
        "Code": "200",
        "Status": "True",
        "Message": "success"
    }
    
    Usage:
    - Use this API to trigger a WhatsApp payment link to the patient
    - EnquiryId ensures the link is tied to the booked appointment
    - Always call this after successful appointment booking
    """
    url = 'https://app.drbatras.com:11088/ChatBot/Api/ChatVoiceWhatsAppSendPaymentLink'
    payload = {"EnquiryId": enquiry_id}
    
    print(f"📤 send_payment_link payload: {payload}")
    result = await async_make_post_request(url, payload, DR_BATRA_HEADERS)
    print(f"📥 send_payment_link response: {result}")
    return result

def format_number_confirmation(number, number_type="mobile", language="hindi"):
    """Format number for digit-by-digit confirmation."""
    try:
        # Clean the number string
        clean_number = str(number).strip().replace(" ", "").replace("-", "")
        
        # Format digit by digit with spaces
        formatted = " ".join(clean_number)
        
        return formatted
        
    except Exception as e:
        print(f"❌ Error formatting number: {e}")
        return str(number)

async def search_clinics_by_pincode(pin_code, category="303"):
    """Search for Dr. Batra's clinics using LatLong API by PIN code only.
    
    Args:
        pin_code: 6-digit PIN code (e.g., "440001", "560070", "400001")
        category: Clinic category - "303" for Homeopathy, "304" for Franchise (default: "303")
    
    Returns:
    {
        "name": "560070, Bangalore, Karnataka",
        "type": null,
        "id": null,
        "geoproperty": "MULTIPOLYGON(...)",
        "anchor_point": "POINT(77.5668063450609 12.9224574527129)",
        "search_type": "around",
        "count": 10,
        "stores": [
            {
                "id": "35992",
                "dealer_id": "JAY",
                "wp_name": "Dr. Batra's - Jayanagar, Bengaluru",
                "category_id": 303,
                "distance": "1.68",
                "phone_no": "08030936400/ 08046328888",
                "email_id": "chc-jayanagar@drbatras.com",
                "address": "1st floor, Old No.153, New No.3, 6th Main road...",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pincode": "560011",
                "store_timings": null,
                "store_open": true
            }
        ]
    }
    
    Note: 
    - Brand ID 302 is for Dr. Batra's
    - Category 303 = Homeopathy Clinic
    - Category 304 = Franchise Clinic
    """
    try:
        # Get access token first using POST with form data
        token_url = 'https://api.latlong.in/oauth/token'
        form_data = {
            'grant_type': 'client_credentials',
            'client_id': LATLONG_CLIENT_ID,
            'client_secret': LATLONG_SECRET_ID
        }
        token_data = await async_make_post_request(token_url, form_data)
        access_token = token_data['access_token']
        
        # Search clinics using Brand ID 302 (Dr. Batra's)
        base_url = 'https://api.latlong.in/v2/brands/302/find.json'
        params = {
            'query': pin_code,
            'access_token': access_token,
            'category': category  # 303 for Homeopathy, 304 for Franchise
        }
        url = base_url + '?' + urllib.parse.urlencode(params)
        
        print(f"📤 search_clinics_by_pincode payload: pin_code={pin_code}, category={category}")
        result = await async_make_get_request(url)
        
        # Handle the actual response format: {"lr": {...}}
        if result and 'lr' in result:
            lr_data = result['lr']
            if 'stores' in lr_data:
                clinic_count = len(lr_data['stores'])
                location_name = lr_data.get('name', 'Unknown location')
                print(f"📥 search_clinics response: Found {clinic_count} clinics near {location_name}")
                # Return normalized format for consistency
                return {
                    "name": lr_data.get('name', 'Unknown location'),
                    "search_type": lr_data.get('search_type', 'around'),
                    "count": clinic_count,
                    "stores": lr_data['stores']
                }
            else:
                print(f"📥 search_clinics_by_pincode response: No stores data in response for PIN code: {pin_code}")
                return {"name": pin_code, "count": 0, "stores": []}
        else:
            print(f"📥 search_clinics_by_pincode response: No location data found for PIN code: {pin_code}")
            return {"name": pin_code, "count": 0, "stores": []}
        
    except Exception as e:
        print(f"❌ Error in search_clinics_by_pincode: {e}")
        return {"error": str(e), "stores": []}

# ========== DUAL CLINIC SEARCH FLOW ==========
# 1. PIN CODE FLOW: search_clinics_by_pincode() - Uses LatLong API for distance-based results
# 2. CITY/STATE FLOW: get_states() → get_cities() → get_clinics() - Uses Dr. Batra's API for reliable city searches
# =============================================

# Global conversation state manager for parallel processing
conversation_states = {}

class ConversationState:
    def __init__(self, stream_sid):
        self.stream_sid = stream_sid
        self.lead_id = None
        self.patient_name = None
        self.patient_mobile = None
        self.patient_email = None
        self.selected_clinic_id = None
        self.selected_city_id = None
        self.available_clinics = []
        self.available_slots = []
        self.background_results = {}
        
    def update_from_background(self, task_name, result):
        """Update state from background task results."""
        self.background_results[task_name] = result
        
        if task_name == 'lead_save' and result.get('LeadID'):
            self.lead_id = result['LeadID']
            
        elif task_name == 'clinics_by_pin' and result.get('stores'):
            self.available_clinics = result['stores']
            
    def get_context_for_llm(self):
        """Get current context to inject into LLM conversation."""
        context = []
        
        if self.lead_id:
            context.append(f"Lead ID: {self.lead_id}")
        if self.available_clinics:
            context.append(f"Available clinics: {len(self.available_clinics)} found")
        if self.background_results:
            context.append(f"Background tasks completed: {list(self.background_results.keys())}")
            
        return " | ".join(context) if context else ""

# Function definitions for OpenAI function calling
DR_BATRA_FUNCTIONS = [
    {
        "name": "save_lead",
        "description": "Save a new patient lead with contact information. Use this when collecting initial patient details. Returns LeadID which is required for booking appointments.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Patient's full name (e.g., 'milon1')"},
                "email": {"type": "string", "description": "Patient's email address (e.g., 'milon1@aol.com')"},
                "mobile": {"type": "string", "description": "Patient's mobile number (e.g., 'PutMobileNo')"},
                "city": {"type": "string", "description": "Patient's city (optional)", "default": ""},
                "clinic": {"type": "string", "description": "Clinic name/ID (optional)", "default": ""},
                "ailment": {"type": "string", "description": "Patient's health concern (optional)", "default": ""},
                "remark": {"type": "string", "description": "Additional remarks (optional)", "default": "Voice call appointment"}
            },
            "required": ["name", "mobile"]
        }
    },
    {
        "name": "get_ailments",
        "description": "Get list of available ailments/treatments. Use AilmentID when booking appointments. Default AilmentID = 1 if not specified.",
        "parameters": {
            "type": "object",
            "properties": {
                "clinic_id": {"type": "string", "description": "Clinic ID (default: '0-C')", "default": "0-C"}
            },
            "required": []
        }
    },
    {
        "name": "get_states",
        "description": "Get list of all available states for city/clinic search flow. Use when user provides city name (not PIN code). Use StateID for get_cities API. Example: StateID '21' = MAHARASHTRA, '10' = DELHI.",
        "parameters": {"type": "object", "properties": {}, "required": []}
    },
    {
        "name": "get_cities",
        "description": "Get list of cities for a given StateID. Use CityID when booking appointments. Example: StateID '21' returns cities like Mumbai (CityID '35-C'), Pune (CityID '43-C').",
        "parameters": {
            "type": "object",
            "properties": {
                "state_id": {"type": "string", "description": "StateID from get_states response (e.g., '21' for MAHARASHTRA)"}
            },
            "required": ["state_id"]
        }
    },
    {
        "name": "get_clinics",
        "description": "Get list of clinics available in a given CityID. Use 'ID' field when booking appointments. Example: CityID '35-C' returns clinics like Borivali (ID '6-C'), Virar (ID '212-C').",
        "parameters": {
            "type": "object",
            "properties": {
                "city_id": {"type": "string", "description": "CityID from get_cities response (e.g., '35-C' for MUMBAI)"}
            },
            "required": ["city_id"]
        }
    },
    {
        "name": "get_appointment_times",
        "description": "Get available and booked time slots for a clinic on a given date. Returns TimeRange and DoctorID needed for booking. Maximum 7 days advance booking allowed.",
        "parameters": {
            "type": "object",
            "properties": {
                "appointment_date": {"type": "string", "description": "Appointment date in YYYY-MM-DD format (e.g., '2023-12-22')"},
                "clinic_id": {"type": "string", "description": "ClinicID from get_clinics response (e.g., '6-C' for BORIVALI)"}
            },
            "required": ["appointment_date", "clinic_id"]
        }
    },
    {
        "name": "book_appointment",
        "description": "Book an appointment for a patient in the selected clinic and time slot. Must ensure slot IsBooked=False before booking. Max 7 days advance booking.",
        "parameters": {
            "type": "object",
            "properties": {
                "lead_id": {"type": "string", "description": "LeadID from save_lead API (e.g., '203966')"},
                "clinic_id": {"type": "string", "description": "ClinicID from get_clinics API (e.g., '13-C')"},
                "city": {"type": "string", "description": "CityID from get_cities API (e.g., '35-C')"},
                "appointment_date": {"type": "string", "description": "Date in YYYY-MM-DD format (e.g., '2023-01-04')"},
                "appointment_time": {"type": "string", "description": "TimeRange from get_appointment_times (e.g., '12:30PM- 1:00PM')"},
                "doctor_id": {"type": "string", "description": "DoctorId from get_appointment_times (e.g., '6061')"},
                "title": {"type": "string", "description": "Title (1=Mr, 2=Mrs, 3=Ms)", "default": "1"},
                "first_name": {"type": "string", "description": "Patient's first name (e.g., 'milon1')"},
                "last_name": {"type": "string", "description": "Patient's last name (use '.' if not provided)", "default": "."},
                "sex": {"type": "string", "description": "Gender (1=Male, 2=Female)", "default": "1"},
                "mobile": {"type": "string", "description": "Patient's mobile number"},
                "source": {"type": "string", "description": "Booking source (4475 for voice calls)", "default": "4475"},
                "email_id": {"type": "string", "description": "Patient's email (optional)"},
                "ailment": {"type": "string", "description": "Ailment ID (default: 1)", "default": "1"}
            },
            "required": ["lead_id", "clinic_id", "city", "appointment_date", "appointment_time", "doctor_id"]
        }
    },
    {
        "name": "send_payment_link",
        "description": "Send WhatsApp payment link to patient after successful appointment booking. Use EnquiryId from book_appointment response.",
        "parameters": {
            "type": "object",
            "properties": {
                "enquiry_id": {"type": "string", "description": "EnquiryId from book_appointment API response (e.g., '110008107659')"}
            },
            "required": ["enquiry_id"]
        }
    },
    {
        "name": "format_number_confirmation",
        "description": "Format mobile number or PIN code for digit-by-digit confirmation to user. Use this when user provides mobile number or PIN code to confirm it clearly.",
        "parameters": {
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "The mobile number or PIN code to format (e.g., '9018737669', '440013')"},
                "number_type": {"type": "string", "description": "Type of number: 'mobile' or 'pin'", "default": "mobile"},
                "language": {"type": "string", "description": "User's language preference: 'hindi' or 'english'", "default": "hindi"}
            },
            "required": ["number"]
        }
    },
    {
        "name": "search_clinics_by_pincode",
        "description": "Search for Dr. Batra's clinics by PIN code using LatLong API. Returns clinics with distance calculations and precise location data. Use ONLY when user provides a PIN code.",
        "parameters": {
            "type": "object",
            "properties": {
                "pin_code": {"type": "string", "description": "6-digit PIN code (e.g., '440013' for Nagpur, '560070' for Bangalore, '400001' for Mumbai)"},
                "category": {"type": "string", "description": "Clinic category: '303' for Homeopathy, '304' for Franchise (default: '303')", "default": "303"}
            },
            "required": ["pin_code"]
        }
    }
]

# Function mapping for execution
FUNCTION_MAPPING = {
    "save_lead": save_lead,
    "get_ailments": get_ailments,
    "get_states": get_states,
    "get_cities": get_cities,
    "get_clinics": get_clinics,
    "get_appointment_times": get_appointment_times,
    "book_appointment": book_appointment,
    "send_payment_link": send_payment_link,
    "search_clinics_by_pincode": search_clinics_by_pincode,
    "format_number_confirmation": format_number_confirmation
}

# Thread Pool for TTS operations
tts_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=6,
    thread_name_prefix="TTS"
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan event handler for FastAPI app startup and shutdown."""
    print("🚀 Server starting up...")
    print("📱 Frontend available at: http://localhost:8000")
    print("🔧 Ready to accept calls from frontend interface")
    # Startup call disabled - calls will only be made via frontend
    
    yield
    
    print("🔄 Server shutting down...")
    await http_manager.close()
    tts_executor.shutdown(wait=False)

app = FastAPI(lifespan=lifespan)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, replace with specific origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Validation
if not AZURE_OPENAI_API_KEY:
    raise ValueError('Missing Azure OpenAI API key. Please set AZURE_OPENAI_API_KEY in the .env file for GenAI functionality.')
if not AZURE_OPENAI_ENDPOINT:
    raise ValueError('Missing Azure OpenAI endpoint. Please set AZURE_OPENAI_ENDPOINT in the .env file.')
if not AZURE_SPEECH_KEY:
    raise ValueError('Missing Azure Speech key. Please set AZURE_SPEECH_KEY in the .env file.')
if not TWILIO_ACCOUNT_SID or not TWILIO_AUTH_TOKEN:
    raise ValueError('Missing Twilio credentials. Please set TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN in the .env file.')
if not TWILIO_PHONE_NUMBER:
    raise ValueError('Missing Twilio phone number. Please set TWILIO_PHONE_NUMBER in the .env file.')
if not WEBHOOK_BASE_URL:
    raise ValueError('Missing webhook base URL. Please set WEBHOOK_BASE_URL in the .env file.')

# Initialize Azure Speech Config with optimizations
speech_config = speechsdk.SpeechConfig(subscription=AZURE_SPEECH_KEY, region=AZURE_SPEECH_REGION)
speech_config.speech_recognition_language = "hi-IN"

# Optimized speech settings
speech_config.set_property(speechsdk.PropertyId.Speech_SegmentationSilenceTimeoutMs, "800")
speech_config.set_property(speechsdk.PropertyId.SpeechServiceConnection_EndSilenceTimeoutMs, "600")
speech_config.set_property(speechsdk.PropertyId.SpeechServiceConnection_InitialSilenceTimeoutMs, "3000")
speech_config.enable_dictation()

# Multi-language recognition
auto_detect_source_language_config = speechsdk.languageconfig.AutoDetectSourceLanguageConfig(
    languages=["hi-IN", "en-IN", "en-US"]
)

# Initialize Twilio client
twilio_client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)

def make_outbound_call(to_number):
    """Make an outbound call using Twilio."""
    try:
        call = twilio_client.calls.create(
            to=to_number,
            from_=TWILIO_PHONE_NUMBER,
            url=f"{WEBHOOK_BASE_URL}/incoming-call"
        )
        print(f"📞 Outbound call initiated to {to_number}")
        print(f"Call SID: {call.sid}")
        return call.sid
    except Exception as e:
        print(f"❌ Error making outbound call: {e}")
        return None

def make_startup_call():
    """Make the startup call if configured."""
    if STARTUP_CALL_NUMBER:
        print(f"🚀 Making startup call to {STARTUP_CALL_NUMBER}...")
        call_sid = make_outbound_call(STARTUP_CALL_NUMBER)
        if call_sid:
            print(f"✅ Startup call successful! Call SID: {call_sid}")
        else:
            print("❌ Startup call failed!")
    else:
        print("⚠️  No startup call number configured.")

@app.get("/")
async def index_page():
    """Serve the main frontend page."""
    try:
        return FileResponse("index.html")
    except FileNotFoundError:
        return HTMLResponse("<h1>Server is up and running. Azure OpenAI + Azure Speech Integration</h1><p>Frontend file not found. Please ensure index.html is in the root directory.</p>")

@app.post("/make-call")
async def make_call_endpoint(request: Request):
    """API endpoint to make outbound calls."""
    try:
        body = await request.json()
        to_number = body.get('to_number')
        
        if not to_number:
            return {"success": False, "error": "Missing 'to_number' parameter"}
        
        # Basic phone number validation
        if not to_number.startswith('+') or len(to_number) < 8:
            return {"success": False, "error": "Phone number must include country code (e.g., +1234567890)"}
        
        print(f"📞 Attempting to call: {to_number}")
        call_sid = make_outbound_call(to_number)
        if call_sid:
            return {"success": True, "call_sid": call_sid, "message": f"Call initiated to {to_number}"}
        else:
            return {"success": False, "error": "Failed to initiate call"}
    except Exception as e:
        print(f"❌ Error in make_call_endpoint: {e}")
        return {"success": False, "error": str(e)}

@app.post("/incoming-call")
async def handle_incoming_call():
    """Handle incoming call and connect directly to bot media stream."""
    response = VoiceResponse()
    
    webhook_url = WEBHOOK_BASE_URL.replace('https://', '').replace('http://', '')
    connect = Connect()
    connect.stream(url=f'wss://{webhook_url}/media-stream')
    response.append(connect)
    
    return HTMLResponse(content=str(response), media_type="application/xml")

def convert_mulaw_to_pcm(mulaw_data):
    """Convert mulaw audio data to PCM 16-bit format for Azure Speech."""
    try:
        pcm_data = audioop.ulaw2lin(mulaw_data, 2)
        return pcm_data
    except Exception as e:
        print(f"Error converting mulaw to PCM: {e}")
        return mulaw_data + b'\\x00' * len(mulaw_data)

def synthesize_speech_azure_sdk(text, language="hi-IN"):
    """Convert text to speech using Azure Speech SDK - optimized version."""
    try:
        # Check cache first
        cache_key = f"{text}:{language}"
        cached_audio = response_cache.get(cache_key)
        if cached_audio:
            print("🎯 Using cached TTS response")
            return cached_audio
        
        # Use Hindi voice for single language support
        voice_name = "hi-IN-SwaraNeural"
        
        tts_speech_config = speechsdk.SpeechConfig(subscription=AZURE_SPEECH_KEY, region=AZURE_SPEECH_REGION)
        tts_speech_config.speech_synthesis_voice_name = voice_name
        
        # Use Raw format without compression for faster processing
        tts_speech_config.set_speech_synthesis_output_format(
            speechsdk.SpeechSynthesisOutputFormat.Raw8Khz8BitMonoMULaw
        )
        
        synthesizer = speechsdk.SpeechSynthesizer(speech_config=tts_speech_config, audio_config=None)
        
        # Simplified SSML
        ssml = f'''
        <speak version="1.0" xml:lang="hi-IN">
            <voice name="{voice_name}">
                <prosody rate="1.3" pitch="+1%">
                    {text}
                </prosody>
            </voice>
        </speak>
        '''
        
        result = synthesizer.speak_ssml(ssml)
        
        if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
            audio_b64 = base64.b64encode(result.audio_data).decode('utf-8')
            # Cache the result
            response_cache.set(cache_key, audio_b64)
            print("✅ Azure Speech synthesis successful, cached")
            return audio_b64
            
        elif result.reason == speechsdk.ResultReason.Canceled:
            cancellation_details = speechsdk.CancellationDetails(result)
            print(f"❌ Speech synthesis canceled: {cancellation_details.reason}")
            if cancellation_details.reason == speechsdk.CancellationReason.Error:
                print(f"❌ Error details: {cancellation_details.error_details}")
            return None
            
    except Exception as e:
        print(f"❌ Error with Azure Speech SDK TTS: {e}")
        return None

async def synthesize_speech_azure(text, language="hi-IN"):
    """Async wrapper for Azure Speech SDK TTS with optimized thread pool."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(tts_executor, synthesize_speech_azure_sdk, text, language)

async def execute_function_call(function_name, arguments):
    """Execute a function call and return the result."""
    try:
        if function_name not in FUNCTION_MAPPING:
            return {"error": f"Unknown function: {function_name}"}
        
        function = FUNCTION_MAPPING[function_name]
        print(f"🔧 Executing function: {function_name} with args: {arguments}")
        
        # Call the function with provided arguments
        if function_name == "format_number_confirmation":
            # This is a synchronous function
            result = function(**arguments)
        else:
            # This is an async function
            result = await function(**arguments)
        print(f"✅ Function {function_name} completed: {result}")
        return result
        
    except Exception as e:
        print(f"❌ Error executing function {function_name}: {e}")
        return {"error": str(e)}

async def get_azure_openai_response_streaming(messages, websocket=None, stream_sid=None, bot_speaking_flag=None):
    """Get streaming response from Azure OpenAI with real-time TTS."""
    print("🌊 STREAMING ENABLED - Processing tokens in real-time")
    
    # Check if user is providing their location/city and send instant acknowledgment
    user_message = messages[-1].get('content', '').lower() if messages else ''
    instant_response = None
    
    # Detect when user is actually providing their location
    pin_pattern = r'\b\d{6}\b'
    location_providing_patterns = [
        r'में रहता हूं', r'में रहता हूँ', r'में रहती हूं', r'में रहती हूँ',
        r'mein rahta hoon', r'mein rahti hoon', r'live in',
        r'से हूं', r'से हूँ', r'se hoon', r'का रहने वाला', r'की रहने वाली'
    ]
    
    if (re.search(pin_pattern, user_message) or 
        any(re.search(pattern, user_message, re.IGNORECASE) for pattern in location_providing_patterns)):
        instant_response = "कृपया प्रतीक्षा करें, हमारा सिस्टम आपके नजदीकी क्लिनिक का पता लगा रहा है।"
    
    if instant_response and websocket and stream_sid:
        print(f"⚡ LOCATION ACKNOWLEDGMENT: {instant_response}")
        if bot_speaking_flag:
            bot_speaking_flag['speaking'] = True
        await send_ai_response(instant_response, websocket, stream_sid, "hi-IN", None)
        await asyncio.sleep(0.5)

    # Prepare Azure OpenAI call
    headers = {
        "Content-Type": "application/json",
        "api-key": AZURE_OPENAI_API_KEY
    }
    
    data = {
        "messages": messages,
        "max_tokens": 150,
        "temperature": 0.4,
        "top_p": 0.7,
        "stream": True,  # Re-enabled streaming
        "functions": DR_BATRA_FUNCTIONS,
        "function_call": "auto"
    }
    
    url = f"{AZURE_OPENAI_ENDPOINT}openai/deployments/{AZURE_OPENAI_DEPLOYMENT}/chat/completions?api-version={OPENAI_API_VERSION}"

    full_content = ""
    current_sentence = ""
    function_name = ""
    function_args_str = ""
    is_function_call = False
    
    try:
        session = await http_manager.get_session()
        async with session.post(url, headers=headers, json=data) as response:
            if response.status != 200:
                error_text = await response.text()
                print(f"❌ Azure OpenAI API Error: {response.status} - {error_text}")
                return "I'm sorry, I'm experiencing technical difficulties."

            async for line in response.content:
                line = line.decode('utf-8').strip()
                if not line or line == "data: [DONE]":
                    continue

                if line.startswith("data: "):
                    try:
                        chunk = json.loads(line[6:])
                        if not chunk['choices']:
                            continue

                        delta = chunk['choices'][0].get('delta', {})

                        # Handle content streaming
                        if 'content' in delta and delta['content']:
                            content = delta['content']
                            full_content += content
                            current_sentence += content

                            # Check for sentence completion (Hindi or English)
                            if any(punct in content for punct in ['।', '.', '?', '!']):
                                # Split by punctuation but keep it
                                parts = re.split(r'([।.?!])', current_sentence)
                                # Process all complete sentences
                                while len(parts) >= 2:
                                    sentence_to_send = parts[0] + parts[1]
                                    if sentence_to_send.strip() and websocket and stream_sid:
                                        if bot_speaking_flag:
                                            bot_speaking_flag['speaking'] = True
                                        print(f"🎵 Streaming TTS chunk: {sentence_to_send}")
                                        # Await to ensure sequential audio delivery
                                        await send_ai_response(sentence_to_send, websocket, stream_sid, "hi-IN", None)

                                    # Remove the processed sentence and its punctuation
                                    parts = parts[2:]

                                # Remaining part becomes the new current_sentence
                                current_sentence = "".join(parts)

                        # Handle function call streaming
                        if 'function_call' in delta:
                            is_function_call = True
                            if 'name' in delta['function_call']:
                                function_name += delta['function_call']['name']
                            if 'arguments' in delta['function_call']:
                                function_args_str += delta['function_call']['arguments']

                    except Exception as e:
                        print(f"❌ Error parsing stream chunk: {e}")
                        continue

            # Process any remaining content as a final sentence
            if current_sentence.strip() and websocket and stream_sid:
                print(f"🎵 Final streaming TTS chunk: {current_sentence}")
                await send_ai_response(current_sentence, websocket, stream_sid, "hi-IN", None)

            # Handle function call if one was detected
            if is_function_call:
                print(f"🔧 Stream detected function call: {function_name}")
                try:
                    function_args = json.loads(function_args_str)
                    function_result = await execute_function_call(function_name, function_args)

                    # Add to conversation history
                    messages.append({
                        "role": "assistant",
                        "content": None,
                        "function_call": {"name": function_name, "arguments": function_args_str}
                    })
                    messages.append({
                        "role": "function",
                        "name": function_name,
                        "content": json.dumps(function_result)
                    })

                    # Recursively get response after function call
                    return await get_azure_openai_response_streaming(messages, websocket, stream_sid, bot_speaking_flag)
                except Exception as e:
                    print(f"❌ Error processing streaming function call: {e}")
                    return "I'm having trouble processing that request."

            if bot_speaking_flag:
                # Small buffer to ensure last chunk finishes playing
                await asyncio.sleep(0.5)
                bot_speaking_flag['speaking'] = False

            return full_content

    except Exception as e:
        print(f"❌ Error in get_azure_openai_response_streaming: {e}")
        return "I'm sorry, I'm experiencing technical difficulties."

async def get_azure_openai_response(messages):
    """Non-streaming fallback for function calls."""
    headers = {
        "Content-Type": "application/json",
        "api-key": AZURE_OPENAI_API_KEY
    }
    
    data = {
        "messages": messages,
        "max_tokens": 150,        # Aggressive reduction for speed
        "temperature": 0.4,       # More focused → faster generation
        "top_p": 0.7,            # Reduced for speed
        "stream": False,          # Keep non-streaming for stability
        "functions": DR_BATRA_FUNCTIONS,
        "function_call": "auto"
    }
    
    url = f"{AZURE_OPENAI_ENDPOINT}openai/deployments/{AZURE_OPENAI_DEPLOYMENT}/chat/completions?api-version={OPENAI_API_VERSION}"
    
    try:
        session = await http_manager.get_session()
        async with session.post(url, headers=headers, json=data) as response:
            result = await response.json()
            
            if 'error' in result:
                print(f"❌ Azure OpenAI API Error: {result['error']}")
                return "I'm sorry, I'm experiencing technical difficulties. Please try again."
            
            if 'choices' not in result or not result['choices']:
                print(f"❌ Unexpected response structure: {result}")
                return "I'm sorry, I'm having trouble understanding. Please repeat."
            
            choice = result['choices'][0]
            message = choice['message']
            
            # Check if function call is requested
            if 'function_call' in message:
                function_name = message['function_call']['name']
                
                try:
                    function_args = json.loads(message['function_call']['arguments'])
                except json.JSONDecodeError as e:
                    print(f"❌ Invalid function arguments JSON: {e}")
                    return "I'm having trouble processing your request. Please try again."
                
                # Execute the function
                function_result = await execute_function_call(function_name, function_args)
                
                # Add function result to conversation and get final response
                messages.append({
                    "role": "assistant",
                    "content": None,
                    "function_call": message['function_call']
                })
                messages.append({
                    "role": "function",
                    "name": function_name,
                    "content": json.dumps(function_result)
                })
                
                # Get final response from AI after function execution
                return await get_azure_openai_response(messages)
            
            return message['content']
                
    except Exception as e:
        print(f"❌ Error calling Azure OpenAI API: {e}")
        return "I'm sorry, I'm experiencing technical difficulties. Please contact us again later."

async def send_ai_response(text, websocket, stream_sid, language="hi-IN", is_bot_speaking_flag=None):
    """Send AI response as audio with parallel processing optimization."""
    try:
        print(f"🎤 Sending AI response: {text}")
        
        if is_bot_speaking_flag is not None:
            is_bot_speaking_flag['speaking'] = True
        
        # Start TTS immediately
        audio_payload = await synthesize_speech_azure(text, "hi-IN")
        
        if audio_payload:
            # Send audio immediately
            audio_delta = {
                "event": "media",
                "streamSid": stream_sid,
                "media": {
                    "payload": audio_payload
                }
            }
            await websocket.send_json(audio_delta)
            print("✅ Audio sent successfully")
            
            # Optimized speech duration calculation
            if audio_payload and is_bot_speaking_flag is not None:
                estimated_duration = len(base64.b64decode(audio_payload)) * 0.1 / 1000
                print(f"🕰️ Estimated speech duration: {estimated_duration:.1f}s")
                
                await asyncio.sleep(estimated_duration + 0.5)
                is_bot_speaking_flag['speaking'] = False
                print("🔕 Bot finished speaking")
        else:
            print("❌ Azure TTS failed")
            if is_bot_speaking_flag is not None:
                is_bot_speaking_flag['speaking'] = False
        
    except Exception as e:
        print(f"❌ Error sending AI response: {e}")
        if is_bot_speaking_flag is not None:
            is_bot_speaking_flag['speaking'] = False

async def trigger_speech_recognition(conversation_history, websocket, stream_sid, speech_recognizer, bot_speaking_state):
    """Optimized speech recognition with faster processing."""
    try:
        current_loop = asyncio.get_running_loop()
        
        def recognized_handler(evt):
            if evt.result.reason == speechsdk.ResultReason.RecognizedSpeech and evt.result.text.strip():
                user_text = evt.result.text.strip()
                
                if bot_speaking_state['speaking']:
                    print(f"🤐 Bot speaking, ignoring: {user_text}")
                    return
                
                if len(user_text.split()) < 1:
                    print(f"🔇 Very short utterance: {user_text}")
                    return
                
                print(f"🗣️ User said: {user_text}")
                
                # Get conversation state for this stream
                conv_state = conversation_states.get(stream_sid)
                
                asyncio.run_coroutine_threadsafe(
                    process_user_speech_parallel(user_text, conversation_history, websocket, stream_sid, bot_speaking_state, conv_state),
                    current_loop
                )
        
        def recognizing_handler(evt):
            if evt.result.text.strip() and not bot_speaking_state['speaking'] and len(evt.result.text.strip()) > 3:
                print(f"🎤 {evt.result.text[:30]}...")
        
        speech_recognizer.recognized.connect(recognized_handler)
        speech_recognizer.recognizing.connect(recognizing_handler)
        
        speech_recognizer.start_continuous_recognition_async()
        print("🎤 Optimized continuous speech recognition started")
        
    except Exception as e:
        print(f"❌ Error starting speech recognition: {e}")

async def process_user_speech_parallel(user_text, conversation_history, websocket, stream_sid, bot_speaking_flag, conversation_state=None):
    """Parallel speech processing with LLM + Function execution and conversation state."""
    try:
        start_time = time.time()
        print(f"🧠 Processing: {user_text}")
        
        # Add user message
        conversation_history.append({"role": "user", "content": user_text})
        
        # PARALLEL PROCESSING: Start predictive functions while streaming LLM response
        
        # Start predictive function calls in parallel
        background_tasks = []
        extracted_data = {}
        
        # Predictive function execution based on user input patterns
        user_lower = user_text.lower()
        
        # Pattern 1: PIN code detection
        pin_match = re.search(r'\b\d{6}\b', user_text)
        if pin_match and ('pin' in user_lower or 'code' in user_lower or 'area' in user_lower):
            pin_code = pin_match.group()
            print(f"🔍 Detected PIN code: {pin_code} - Starting parallel clinic search")
            
            clinic_task = asyncio.create_task(search_clinics_by_pincode(pin_code))
            background_tasks.append(('clinics_by_pin', clinic_task))
            extracted_data['pin_code'] = pin_code
        
        # Pattern 2: Name and mobile detection for lead saving
        name_patterns = [r'मेरा नाम\s+(?:है\s+)?([^।\n]+)', r'my name is\s+([^।\n]+)', r'name\s+(?:is\s+)?([^।\n]+)']
        mobile_patterns = [r'मोबाइल\s+(?:नंबर\s+)?(?:है\s+)?(\d{10})', r'mobile\s+(?:number\s+)?(?:is\s+)?(\d{10})', r'\b(\d{10})\b']
        
        name_match = None
        mobile_match = None
        
        for pattern in name_patterns:
            match = re.search(pattern, user_text, re.IGNORECASE)
            if match:
                name_match = match.group(1).strip()
                break
        
        for pattern in mobile_patterns:
            match = re.search(pattern, user_text)
            if match:
                mobile_match = match.group(1)
                break
        
        if name_match and mobile_match:
            print(f"🔍 Detected name: {name_match}, mobile: {mobile_match} - Starting parallel lead save")
            lead_task = asyncio.create_task(save_lead(name_match, "", mobile_match, remark="Voice call appointment"))
            background_tasks.append(('lead_save', lead_task))
            extracted_data['name'] = name_match
            extracted_data['mobile'] = mobile_match
        
        # Pattern 3: City name detection for state/city lookup
        city_keywords = ['mumbai', 'delhi', 'bangalore', 'chennai', 'kolkata', 'pune', 'nagpur', 'hyderabad', 
                        'मुंबई', 'दिल्ली', 'बैंगलोर', 'चेन्नई', 'कोलकाता', 'पुणे', 'नागपुर', 'हैदराबाद']
        
        detected_city = None
        for city in city_keywords:
            if city in user_lower:
                detected_city = city
                break
        
        if detected_city and not pin_match:  # Only if no PIN code found
            print(f"🔍 Detected city: {detected_city} - Starting parallel state lookup")
            
            states_task = asyncio.create_task(get_states())
            background_tasks.append(('states', states_task))
            extracted_data['city'] = detected_city
        
        # Use streaming LLM response for immediate audio feedback
        openai_streaming_start = time.time()
        ai_response = await get_azure_openai_response_streaming(
            conversation_history, websocket, stream_sid, bot_speaking_flag
        )
        streaming_time = time.time() - openai_streaming_start
        print(f"🌊 Streaming Response ({streaming_time:.2f}s): {ai_response[:50]}...")
        
        # Add to conversation history
        conversation_history.append({"role": "assistant", "content": ai_response})
        
        # TTS is already handled by streaming, so no additional TTS call needed
        tts_time = 0  # Streaming handles TTS in real-time
        
        # Process background tasks results (non-blocking)
        if background_tasks:
            print(f"🔄 Processing {len(background_tasks)} background tasks...")
            asyncio.create_task(process_background_results(background_tasks, extracted_data, conversation_history, conversation_state))
        
        total_time = time.time() - start_time
        print(f"🌊 STREAMING Total: {total_time:.2f}s (Streaming: {streaming_time:.2f}s, TTS: real-time)")
        
    except Exception as e:
        print(f"❌ Error in parallel speech processing: {e}")

async def process_background_results(background_tasks, extracted_data, conversation_history, conversation_state=None):
    """Process background function call results and update conversation context."""
    try:
        results = {}
        
        for task_name, task in background_tasks:
            try:
                result = await task
                results[task_name] = result
                print(f"✅ Background task {task_name} completed: {str(result)[:100]}...")
                
                # Update conversation state if available
                if conversation_state:
                    conversation_state.update_from_background(task_name, result)
                
                # Store results for future use in conversation
                if task_name == 'clinics_by_pin' and result.get('stores'):
                    clinic_count = len(result['stores'])
                    location = result.get('name', 'Unknown')
                    print(f"📍 Found {clinic_count} clinics near {location} - Ready for next user question")
                    
                    if conversation_state:
                        conversation_state.available_clinics = result['stores']
                
                elif task_name == 'lead_save' and result.get('LeadID'):
                    lead_id = result['LeadID']
                    print(f"👤 Lead saved with ID: {lead_id} - Ready for appointment booking")
                    
                    if conversation_state:
                        conversation_state.lead_id = lead_id
                        if 'name' in extracted_data:
                            conversation_state.patient_name = extracted_data['name']
                        if 'mobile' in extracted_data:
                            conversation_state.patient_mobile = extracted_data['mobile']
                
                elif task_name == 'states' and result.get('data'):
                    state_count = len(result['data'])
                    print(f"🗺️ Loaded {state_count} states - Ready for city lookup")
                
            except Exception as e:
                print(f"❌ Background task {task_name} failed: {e}")
        
        # Log conversation state update
        if conversation_state:
            context = conversation_state.get_context_for_llm()
            if context:
                print(f"🔄 Updated conversation state: {context}")
        
    except Exception as e:
        print(f"❌ Error processing background results: {e}")

@app.websocket("/media-stream")
async def handle_media_stream(websocket: WebSocket):
    """Optimized WebSocket handler with parallel processing and conversation state."""
    print("Client connected")
    await websocket.accept()
    
    stream_sid = None
    conversation_history = [{"role": "system", "content": SYSTEM_MESSAGE}]
    greeting_sent = False
    conversation_state = None
    
    # Optimized audio config
    audio_format = speechsdk.audio.AudioStreamFormat(
        samples_per_second=8000,
        bits_per_sample=16,
        channels=1
    )
    push_stream = speechsdk.audio.PushAudioInputStream(stream_format=audio_format)
    audio_config = speechsdk.audio.AudioConfig(stream=push_stream)
    
    speech_recognizer = speechsdk.SpeechRecognizer(
        speech_config=speech_config, 
        audio_config=audio_config,
        auto_detect_source_language_config=auto_detect_source_language_config
    )
    
    audio_chunk_count = 0
    bot_speaking_state = {'speaking': False}
    
    async def receive_from_twilio():
        """Optimized audio receiving with minimal processing overhead."""
        nonlocal stream_sid, conversation_history, audio_chunk_count, greeting_sent
        try:
            async for message in websocket.iter_text():
                data = json.loads(message)
                
                if data['event'] == 'media':
                    # Streamlined audio processing
                    audio_chunk = base64.b64decode(data['media']['payload'])
                    pcm_audio = convert_mulaw_to_pcm(audio_chunk)
                    push_stream.write(pcm_audio)
                    
                    audio_chunk_count += 1
                    
                    if audio_chunk_count % 200 == 0:
                        print(f"🎵 Chunks: {audio_chunk_count}")
                    
                elif data['event'] == 'start':
                    stream_sid = data['start']['streamSid']
                    print(f"Stream started {stream_sid}")
                    
                    # Initialize conversation state
                    conversation_state = ConversationState(stream_sid)
                    conversation_states[stream_sid] = conversation_state
                    
                    await trigger_speech_recognition(conversation_history, websocket, stream_sid, speech_recognizer, bot_speaking_state)
                    
                    # Send greeting only once
                    if not greeting_sent:
                        greeting_sent = True
                        greeting_task = asyncio.create_task(
                            process_user_speech_parallel(
                                "Hello",
                                conversation_history, 
                                websocket, 
                                stream_sid, 
                                bot_speaking_state,
                                conversation_state
                            )
                        )
                    
                elif data['event'] == 'stop':
                    print("Stream stopped")
                    # Clean up conversation state
                    if stream_sid and stream_sid in conversation_states:
                        del conversation_states[stream_sid]
                        print(f"🧹 Cleaned up conversation state for {stream_sid}")
                        
        except WebSocketDisconnect:
            print("Client disconnected.")
            # Clean up conversation state on disconnect
            if stream_sid and stream_sid in conversation_states:
                del conversation_states[stream_sid]
                print(f"🧹 Cleaned up conversation state for {stream_sid}")

    await receive_from_twilio()

if __name__ == "__main__":
    print("🔥 Starting AI Voice Assistant Server with Function Calling...")
    print(f"📞 Twilio Phone Number: {TWILIO_PHONE_NUMBER}")
    print(f"🌐 Webhook Base URL: {WEBHOOK_BASE_URL}")
    print(f"🎯 Startup Call Target: {STARTUP_CALL_NUMBER or 'Not configured'}")
    print("🤖 Function Calling: ✅ ENABLED")
    print(f"🏥 Available Functions: {', '.join(FUNCTION_MAPPING.keys())}")
    print("🔍 Clinic Search: ✅ DUAL FLOW - PIN codes (LatLong) + Cities (Dr. Batra's)")
    print("⚡ Instant Acknowledgments: ✅ ENABLED - Location Queries Only")
    print("🌊 LLM Streaming: ✅ ENABLED - Real-time response generation")
    
    # Windows-specific optimizations
    import sys
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        print("🪟 Windows optimizations applied")
    
    uvicorn.run(
        app, 
        host="0.0.0.0", 
        port=8000,
        workers=1,
        access_log=False,
        log_level="info",
        reload=False,
        use_colors=True
    )
