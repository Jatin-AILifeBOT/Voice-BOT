#!/usr/bin/env python3
"""
Voice Bot Server Startup Script
This script starts the FastAPI server for the Voice Bot application.
"""

import os
import sys
import uvicorn
from pathlib import Path

# Add the src directory to the Python path
src_path = Path(__file__).parent / "src"
sys.path.insert(0, str(src_path))

def main():
    """Start the FastAPI server."""
    print("🚀 Starting Voice Bot Server...")
    print("📱 Frontend will be available at: http://localhost:8000")
    print("📡 API endpoints:")
    print("   - POST /make-call - Initiate outbound calls")
    print("   - POST /incoming-call - Handle incoming calls")
    print("   - WebSocket /media-stream - Media stream handling")
    print("")
    print("💡 Make sure your .env file is configured with:")
    print("   - TWILIO_ACCOUNT_SID")
    print("   - TWILIO_AUTH_TOKEN") 
    print("   - TWILIO_PHONE_NUMBER")
    print("   - WEBHOOK_BASE_URL")
    print("   - AZURE_OPENAI_API_KEY")
    print("   - AZURE_OPENAI_ENDPOINT")
    print("   - AZURE_SPEECH_KEY")
    print("   - AZURE_SPEECH_REGION")
    print("")
    
    try:
        # Import the FastAPI app
        from src import api_integration
        
        # Start the server
        uvicorn.run(
            "src.api_integration:app",
            host="0.0.0.0",
            port=8000,
            reload=False,  # Set to True for development
            log_level="info"
        )
    except KeyboardInterrupt:
        print("\n👋 Server stopped by user")
    except Exception as e:
        print(f"❌ Error starting server: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
