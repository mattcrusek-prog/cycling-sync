#!/usr/bin/env python3
"""
Complete cycling data sync: MacroFactor + Garmin + Xert + Strava → Google Sheets
Pulls weight, nutrition, sleep, HRV, power signature, and activities weekly.
Runs via GitHub Actions every Monday morning (pulls previous Mon-Sun data).
"""

import os
import json
import requests
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
import base64

# Google Sheets API
from google.oauth2 import service_account
from googleapiclient.discovery import build


class MacroFactorClient:
    """MacroFactor API client for nutrition data"""
    
    BASE_URL = "https://api.macrofactor.com"
    
    def __init__(self, email: str, password: str):
        self.email = email
        self.password = password
        self.session = requests.Session()
        self.token = None
        self._login()
    
    def _login(self):
        """Authenticate with MacroFactor"""
        try:
            response = self.session.post(
                f"{self.BASE_URL}/v1/auth/login",
                json={"email": self.email, "password": self.password}
            )
            response.raise_for_status()
            data = response.json()
            self.token = data.get("token") or data.get("access_token")
            self.session.headers.update({"Authorization": f"Bearer {self.token}"})
            print("✓ MacroFactor authenticated")
        except Exception as e:
            print(f"✗ MacroFactor login failed: {e}")
            raise
    
    def get_weight_entries(self, days_back: int = 7) -> Dict[str, Any]:
        """Get most recent weight entry"""
        try:
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days_back)
            
            response = self.session.get(
                f"{self.BASE_URL}/v1/weight",
                params={"start_date": start_date, "end_date": end_date}
            )
            response.raise_for_status()
            
            data = response.json()
            entries = data.get("data", [])
            
            if entries:
                latest = max(entries, key=lambda x: x.get("date", ""))
                return {"weight": latest.get("weight"), "date": latest.get("date")}
            return {}
        except Exception as e:
            print(f"✗ MacroFactor weight fetch failed: {e}")
            return {}
    
    def get_weekly_nutrition(self, days_back: int = 7) -> Dict[str, Any]:
        """Get this week's nutrition summary"""
        try:
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days_back)
            
            response = self.session.get(
                f"{self.BASE_URL}/v1/nutrition-summary",
                params={"start_date": start_date, "end_date": end_date}
            )
            response.raise_for_status()
            
            data = response.json()
            days_data = data.get("data", [])
            
            if days_data:
                total_cals = sum(d.get("calories", 0) for d in days_data)
                total_protein = sum(d.get("protein", 0) for d in days_data)
                days_count = len(days_data)
                
                return {
                    "avg_calories": round(total_cals / days_count) if days_count > 0 else 0,
                    "avg_protein": round(total_protein / days_count) if days_count > 0 else 0,
                    "total_days": days_count
                }
            return {}
        except Exception as e:
            print(f"✗ MacroFactor nutrition fetch failed: {e}")
            return {}


class XertClient:
    """Xert API client for fitness signature and training data"""
    
    BASE_URL = "https://www.xertonline.com/oauth"
    
    def __init__(self, email: str, password: str):
        self.email = email
        self.password = password
        self.session = requests.Session()
        self.access_token = None
        self._get_token()
    
    def _get_token(self):
        """Generate access token from email/password via OAuth"""
        try:
            response = self.session.post(
                f"{self.BASE_URL}/token",
                auth=("xert_public", "xert_public"),
                data={
                    "grant_type": "password",
                    "username": self.email,
                    "password": self.password
                }
            )
            response.raise_for_status()
            data = response.json()
            self.access_token = data.get("access_token")
            self.session.headers.update({"Authorization": f"Bearer {self.access_token}"})
            print("✓ Xert authenticated")
        except Exception as e:
            print(f"✗ Xert authentication failed: {e}")
            raise
    
    def get_fitness_signature(self) -> Dict[str, Any]:
        """Get current fitness signature (TP, HIE, PP)"""
        try:
            response = self.session.get(f"{self.BASE_URL}/athlete")
            response.raise_for_status()
            
            data = response.json()
            athlete = data.get("athlete", {})
            
            # Latest signature
            sig = athlete.get("signature", {})
            
            return {
                "tp": sig.get("threshold_power"),
                "hie": sig.get("high_intensity_energy"),
                "pp": sig.get("peak_power")
            }
        except Exception as e:
            print(f"✗ Xert fitness signature fetch failed: {e}")
            return {}
    
    def get_weekly_training_load(self, days_back: int = 7) -> Dict[str, Any]:
        """Get this week's training load and XSS"""
        try:
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days_back)
            
            response = self.session.get(
                f"{self.BASE_URL}/activities",
                params={
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat()
                }
            )
            response.raise_for_status()
            
            data = response.json()
            activities = data.get("activities", [])
            
            total_xss = sum(a.get("xss", 0) for a in activities)
            
            return {
                "weekly_xss": round(total_xss),
                "activity_count": len(activities)
            }
        except Exception as e:
            print(f"✗ Xert training load fetch failed: {e}")
            return {}


class GarminClient:
    """Garmin Connect API client for sleep, HRV, HR, and wellness data"""
    
    def __init__(self, email: str, password: str):
        self.email = email
        self.password = password
        self.session = requests.Session()
        self.auth_token = None
        self._login()
    
    def _login(self):
        """Authenticate with Garmin Connect"""
        try:
            # This uses the unofficial garminconnect library approach
            # Requires: pip install garminconnect
            from garminconnect import Garmin
            
            self.garmin = Garmin(self.email, self.password)
            self.garmin.login()
            print("✓ Garmin authenticated")
        except ImportError:
            print("⚠ garminconnect library not installed")
            print("  Run: pip install garminconnect")
            self.garmin = None
        except Exception as e:
            print(f"✗ Garmin login failed: {e}")
            self.garmin = None
    
    def get_weekly_sleep(self, days_back: int = 7) -> Dict[str, Any]:
        """Get sleep data for the week"""
        try:
            if not self.garmin:
                return {}
            
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days_back)
            
            sleep_data = []
            current = start_date
            while current <= end_date:
                try:
                    day_sleep = self.garmin.get_sleep_data(current.isoformat())
                    sleep_data.append(day_sleep)
                except:
                    pass
                current += timedelta(days=1)
            
            if sleep_data:
                avg_sleep = sum(s.get("duration", 0) for s in sleep_data) / len(sleep_data) / 3600 / 1000
                # Deep sleep percentage (rough estimate)
                deep_pct = sum(s.get("deepSleepSeconds", 0) or 0 for s in sleep_data) / sum(s.get("duration", 0) or 1 for s in sleep_data) * 100
                
                return {
                    "sleep_hrs": round(avg_sleep, 1),
                    "sleep_quality": round(deep_pct, 0)
                }
            return {}
        except Exception as e:
            print(f"✗ Garmin sleep fetch failed: {e}")
            return {}
    
    def get_weekly_hrv(self, days_back: int = 7) -> Dict[str, Any]:
        """Get HRV for the week"""
        try:
            if not self.garmin:
                return {}
            
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days_back)
            
            hrv_data = []
            current = start_date
            while current <= end_date:
                try:
                    day_hrv = self.garmin.get_heart_rate_variability_data(current.isoformat())
                    if day_hrv and day_hrv.get("lastNightFiveMinuteValue"):
                        hrv_data.append(day_hrv.get("lastNightFiveMinuteValue"))
                except:
                    pass
                current += timedelta(days=1)
            
            if hrv_data:
                return {"hrv": round(sum(hrv_data) / len(hrv_data), 0)}
            return {}
        except Exception as e:
            print(f"✗ Garmin HRV fetch failed: {e}")
            return {}
    
    def get_weekly_resting_hr(self, days_back: int = 7) -> Dict[str, Any]:
        """Get resting heart rate for the week"""
        try:
            if not self.garmin:
                return {}
            
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days_back)
            
            rhr_data = []
            current = start_date
            while current <= end_date:
                try:
                    day_summary = self.garmin.get_heart_rate_data(current.isoformat())
                    if day_summary and "restingHeartRate" in day_summary:
                        rhr_data.append(day_summary.get("restingHeartRate"))
                except:
                    pass
                current += timedelta(days=1)
            
            if rhr_data:
                return {"resting_hr": round(sum(rhr_data) / len(rhr_data), 0)}
            return {}
        except Exception as e:
            print(f"✗ Garmin resting HR fetch failed: {e}")
            return {}
    
    def get_weekly_body_battery(self, days_back: int = 7) -> Dict[str, Any]:
        """Get average body battery for the week"""
        try:
            if not self.garmin:
                return {}
            
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days_back)
            
            battery_data = []
            current = start_date
            while current <= end_date:
                try:
                    day_battery = self.garmin.get_body_battery_data(current.isoformat())
                    if day_battery and "currentBattery" in day_battery:
                        battery_data.append(day_battery.get("currentBattery"))
                except:
                    pass
                current += timedelta(days=1)
            
            if battery_data:
                return {"body_battery": round(sum(battery_data) / len(battery_data), 0)}
            return {}
        except Exception as e:
            print(f"✗ Garmin body battery fetch failed: {e}")
            return {}
    
    def get_weekly_stress(self, days_back: int = 7) -> Dict[str, Any]:
        """Get average stress level for the week"""
        try:
            if not self.garmin:
                return {}
            
            end_date = datetime.now().date()
            start_date = end_date - timedelta(days=days_back)
            
            stress_data = []
            current = start_date
            while current <= end_date:
                try:
                    day_stress = self.garmin.get_stress_data(current.isoformat())
                    if day_stress and "avgStressLevel" in day_stress:
                        stress_data.append(day_stress.get("avgStressLevel"))
                except:
                    pass
                current += timedelta(days=1)
            
            if stress_data:
                return {"avg_stress": round(sum(stress_data) / len(stress_data), 0)}
            return {}
        except Exception as e:
            print(f"✗ Garmin stress fetch failed: {e}")
            return {}
    
    def get_vo2_max(self) -> Dict[str, Any]:
        """Get current VO2 max estimate"""
        try:
            if not self.garmin:
                return {}
            
            data = self.garmin.get_personal_record()
            
            if data:
                for record in data:
                    if record.get("recordType") == "VO2_MAX":
                        return {"vo2_max": round(record.get("value"), 1)}
            
            return {}
        except Exception as e:
            print(f"✗ Garmin VO2 max fetch failed: {e}")
            return {}


class StravaClient:
    """Strava API client"""
    
    BASE_URL = "https://www.strava.com/api/v3"
    
    def __init__(self, access_token: str):
        self.access_token = access_token
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {access_token}"})
    
    def get_weekly_activities(self, days_back: int = 7) -> Dict[str, Any]:
        """Get activities from past week"""
        try:
            after = int((datetime.now() - timedelta(days=days_back)).timestamp())
            
            response = self.session.get(
                f"{self.BASE_URL}/athlete/activities",
                params={"after": after, "per_page": 50}
            )
            response.raise_for_status()
            
            activities = response.json()
            
            total_distance = 0
            total_time = 0
            count = 0
            
            for activity in activities:
                total_distance += activity.get("distance", 0) / 1000
                total_time += activity.get("moving_time", 0) / 3600
                count += 1
            
            print(f"✓ Strava: {count} activities found")
            return {
                "activity_count": count,
                "total_distance_km": round(total_distance, 1),
                "total_time_hrs": round(total_time, 1)
            }
        except Exception as e:
            print(f"✗ Strava fetch failed: {e}")
            return {}


class GoogleSheetsClient:
    """Google Sheets API client"""
    
    def __init__(self, credentials_json: str, sheet_id: str):
        self.sheet_id = sheet_id
        try:
            creds_dict = json.loads(credentials_json)
            self.credentials = service_account.Credentials.from_service_account_info(
                creds_dict,
                scopes=['https://www.googleapis.com/auth/spreadsheets']
            )
            self.service = build('sheets', 'v4', credentials=self.credentials)
            print("✓ Google Sheets authenticated")
        except Exception as e:
            print(f"✗ Google Sheets auth failed: {e}")
            raise
    
    def append_weekly_row(self, data: Dict[str, Any]):
        """Append a row with this week's data"""
        try:
            # Format: Date, Weight, Avg Cal, Protein, Sleep, Sleep Quality, HRV, RHR, 
            #         Body Battery, Stress, VO2Max, TP, HIE, PP, XSS, Activities, Distance, Notes
            row = [
                datetime.now().strftime("%Y-%m-%d"),
                data.get("weight", ""),
                data.get("avg_calories", ""),
                data.get("avg_protein", ""),
                data.get("sleep_hrs", ""),
                data.get("sleep_quality", ""),
                data.get("hrv", ""),
                data.get("resting_hr", ""),
                data.get("body_battery", ""),
                data.get("avg_stress", ""),
                data.get("vo2_max", ""),
                data.get("tp", ""),
                data.get("hie", ""),
                data.get("pp", ""),
                data.get("weekly_xss", ""),
                data.get("activity_count", ""),
                data.get("total_distance_km", ""),
                ""  # Notes column for manual entry
            ]
            
            self.service.spreadsheets().values().append(
                spreadsheetId=self.sheet_id,
                range="Weekly Log!A:R",
                valueInputOption="USER_ENTERED",
                body={"values": [row]}
            ).execute()
            
            print(f"✓ Google Sheets updated with weekly data")
        except Exception as e:
            print(f"✗ Google Sheets update failed: {e}")


def main():
    """Main sync function"""
    print("🚴 Cycling Data Sync Started")
    print("=" * 60)
    
    # Load credentials from environment
    mf_email = os.getenv("MACROFACTOR_EMAIL")
    mf_password = os.getenv("MACROFACTOR_PASSWORD")
    xert_email = os.getenv("XERT_EMAIL")
    xert_password = os.getenv("XERT_PASSWORD")
    garmin_email = os.getenv("GARMIN_EMAIL")
    garmin_password = os.getenv("GARMIN_PASSWORD")
    strava_token = os.getenv("STRAVA_ACCESS_TOKEN")
    sheet_id = os.getenv("GOOGLE_SHEETS_ID")
    google_creds = os.getenv("GOOGLE_CREDENTIALS_JSON")
    
    required = [mf_email, mf_password, xert_email, xert_password, garmin_email, garmin_password, 
                strava_token, sheet_id, google_creds]
    
    if not all(required):
        missing = [
            "MACROFACTOR_EMAIL", "MACROFACTOR_PASSWORD", "XERT_EMAIL", "XERT_PASSWORD",
            "GARMIN_EMAIL", "GARMIN_PASSWORD", "STRAVA_ACCESS_TOKEN",
            "GOOGLE_SHEETS_ID", "GOOGLE_CREDENTIALS_JSON"
        ]
        print("✗ Missing required environment variables:")
        for i, var in enumerate(missing):
            if not required[i]:
                print(f"  - {var}")
        return
    
    # Fetch data from each source
    print("\nFetching data...")
    
    # MacroFactor
    mf = MacroFactorClient(mf_email, mf_password)
    weight_data = mf.get_weight_entries()
    nutrition_data = mf.get_weekly_nutrition()
    
    # Xert
    xert = XertClient(xert_email, xert_password)
    sig_data = xert.get_fitness_signature()
    training_data = xert.get_weekly_training_load()
    
    # Garmin
    garmin = GarminClient(garmin_email, garmin_password)
    sleep_data = garmin.get_weekly_sleep()
    hrv_data = garmin.get_weekly_hrv()
    rhr_data = garmin.get_weekly_resting_hr()
    battery_data = garmin.get_weekly_body_battery()
    stress_data = garmin.get_weekly_stress()
    vo2_data = garmin.get_vo2_max()
    
    # Strava
    strava = StravaClient(strava_token)
    activity_data = strava.get_weekly_activities()
    
    # Combine all data
    combined = {
        "weight": weight_data.get("weight"),
        **nutrition_data,
        **sig_data,
        **training_data,
        **sleep_data,
        **hrv_data,
        **rhr_data,
        **battery_data,
        **stress_data,
        **vo2_data,
        **activity_data
    }
    
    # Print summary
    print(f"\nData collected:")
    print(f"  Weight: {combined.get('weight')} lbs")
    print(f"  Avg Calories: {combined.get('avg_calories')} kcal")
    print(f"  Avg Protein: {combined.get('avg_protein')}g")
    print(f"  Sleep: {combined.get('sleep_hrs')} hrs ({combined.get('sleep_quality', 0)}% quality)")
    print(f"  HRV: {combined.get('hrv')}")
    print(f"  Resting HR: {combined.get('resting_hr')} bpm")
    print(f"  Body Battery: {combined.get('body_battery')}")
    print(f"  Fitness: TP={combined.get('tp')}W, HIE={combined.get('hie')}kJ, PP={combined.get('pp')}W")
    print(f"  Weekly XSS: {combined.get('weekly_xss')}")
    print(f"  Activities: {combined.get('activity_count')}, {combined.get('total_distance_km')} km")
    
    # Write to Google Sheets
    print("\nUpdating Google Sheets...")
    sheets = GoogleSheetsClient(google_creds, sheet_id)
    sheets.append_weekly_row(combined)
    
    print("\n✓ Sync complete!")


if __name__ == "__main__":
    main()
