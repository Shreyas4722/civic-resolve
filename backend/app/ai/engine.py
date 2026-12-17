import os
import re
import json
import math
from collections import Counter
from typing import Dict, Any, List, Optional, Tuple

from app import taxonomy
from app.ai import classifier

DATASET_PATH = os.path.join(os.path.dirname(__file__), "data", "municipal_civic_dataset.json")

# Words that mark a report as an immediate danger to people (severity Critical).
CRITICAL_TRIGGERS = [
    "open manhole", "live wire", "hanging wire", "snapped wire", "death trap",
    "sparking", "transformer fire", "blast", "explosion", "sinkhole", "cave in",
    "dead animal", "carcass", "drowning", "flood", "submerged",
]

STOPWORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and", "any", "are",
    "as", "at", "be", "because", "been", "before", "being", "below", "between", "both", "but",
    "by", "can", "did", "do", "does", "doing", "don", "down", "during", "each", "few", "for",
    "from", "further", "had", "has", "have", "having", "he", "her", "here", "hers", "herself",
    "him", "himself", "his", "how", "i", "if", "in", "into", "is", "it", "its", "itself", "just",
    "me", "more", "most", "my", "myself", "no", "nor", "not", "now", "of", "off", "on", "once",
    "only", "or", "other", "our", "ours", "ourselves", "out", "over", "own", "s", "same", "she",
    "should", "so", "some", "such", "t", "than", "that", "the", "their", "theirs", "them",
    "themselves", "then", "there", "these", "they", "this", "those", "through", "to", "too",
    "under", "until", "up", "very", "was", "we", "were", "what", "when", "where", "which",
    "while", "who", "whom", "why", "will", "with", "you", "your", "yours", "yourself", "yourselves"
}

def tokenize(text: str) -> List[str]:
    clean = re.sub(r"[^a-zA-Z0-9\s-]", " ", text.lower())
    tokens = clean.split()
    return [t for t in tokens if len(t) > 1 and t not in STOPWORDS]

def cosine_similarity(vec1: Counter, vec2: Counter) -> float:
    intersection = set(vec1.keys()) & set(vec2.keys())
    if not intersection:
        return 0.0
    dot_product = sum(vec1[k] * vec2[k] for k in intersection)
    mag1 = math.sqrt(sum(v ** 2 for v in vec1.values()))
    mag2 = math.sqrt(sum(v ** 2 for v in vec2.values()))
    if mag1 == 0 or mag2 == 0:
        return 0.0
    return dot_product / (mag1 * mag2)

# Button labels the chat sends when a citizen taps them; never a place name.
LOCATION_BUTTON = re.compile(r"^\s*(add|change|set|pick)\s+location\s*$", re.IGNORECASE)

class LocalCivicAIEngine:
    def __init__(self, dataset_path: str = DATASET_PATH):
        self.dataset_path = dataset_path
        self.data: Dict[str, Any] = {}
        self.categories: List[Dict[str, Any]] = []
        self.helplines: List[Dict[str, Any]] = []
        self.faqs: List[Dict[str, Any]] = []
        self.training_intents: List[Dict[str, Any]] = []
        self.load_dataset()

    def load_dataset(self):
        if os.path.exists(self.dataset_path):
            with open(self.dataset_path, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        else:
            self.data = {
                "categories": [],
                "helplines": [],
                "citizen_charter_faqs": [],
                "training_intents": [],
            }

        # Complaint categories are BBMP's 40 types (app/data/bbmp/taxonomy.json). The old
        # dataset's example complaints are renamed to them.
        self.categories = taxonomy.engine_categories()
        for intent in self.data.get("training_intents", []):
            c = taxonomy.category(intent.get("category", ""))
            if c:
                intent["category"], intent["department"] = c["name"], c["department"]
        self.helplines = self.data.get("helplines", [])
        self.faqs = self.data.get("citizen_charter_faqs", [])
        self.training_intents = self.data.get("training_intents", [])

    def get_stats(self) -> Dict[str, Any]:
        return {
            "dataset_name": self.data.get("metadata", {}).get("dataset_name", "Municipal Civic Dataset"),
            "version": self.data.get("metadata", {}).get("version", "2.4.0"),
            "categories_count": len(self.categories),
            "subcategories_count": sum(len(c.get("subcategories", [])) for c in self.categories),
            "faqs_count": len(self.faqs),
            "helplines_count": len(self.helplines),
            "training_samples_count": len(self.training_intents),
            "engine": "Local NLP & Semantic Similarity Engine (Zero API Keys)",
            "status": "Ready",
        }

    def extract_location(self, text: str) -> Optional[str]:
        # Pattern 1: Prepositional location phrases
        patterns = [
            r"\b(?:near|at|opposite(?:\s+to)?|behind|in\s+front\s+of|beside|around|outside|along)\s+([A-Za-z0-9\s,./'-]+?)(?:[.,;]|\b(?:please|pls|it|and|which|very|since)\b|$)",
            r"\b(\d{1,4}(?:st|nd|rd|th)?\s+(?:main|cross|block|stage|sector|lane|street|avenue|layout|nagar|road)[A-Za-z0-9\s,./'-]*?)(?:[.,;]|\b(?:please|pls|it|and)\b|$)",
            r"\b(near\s+[A-Za-z0-9\s]+)",
        ]
        for p in patterns:
            match = re.search(p, text, re.IGNORECASE)
            if match:
                loc = match.group(1).strip()
                # Clean trailing artifacts
                loc = re.sub(r"\s+", " ", loc)
                if len(loc) >= 3 and not any(w in loc.lower() for w in ["help", "me", "report", "incident", "issue"]):
                    return loc.title()
        return None

    def classify_grievance(self, text: str) -> Dict[str, Any]:
        """Category, department, severity, response-time target and a title for a complaint.

        Uses the trained classifier (app/ai/classifier.py) when its model file is present,
        and the older keyword matching below when it is not.
        """
        text_lower = text.lower()
        prediction = classifier.predict(text)
        if prediction:
            return self._from_prediction(text, text_lower, prediction)

        tokens = tokenize(text)
        token_vec = Counter(tokens)

        best_category = None
        best_subcategory = None
        highest_score = 0.0

        for cat in self.categories:
            cat_name = cat.get("name", "")
            dept_name = cat.get("department", "")

            for sub in cat.get("subcategories", []):
                score = 0.0
                keywords = sub.get("keywords", [])
                for kw in keywords:
                    kw_lower = kw.lower()
                    if kw_lower in text_lower:
                        score += 3.0  # Exact multi-word match
                    else:
                        kw_tokens = tokenize(kw_lower)
                        if kw_tokens:
                            match_count = sum(1 for t in kw_tokens if t in tokens)
                            score += (match_count / len(kw_tokens)) * 1.5

                # Check training similarity
                sub_vec = Counter(tokenize(sub.get("name", "") + " " + " ".join(keywords)))
                sim = cosine_similarity(token_vec, sub_vec)
                score += sim * 2.0

                if score > highest_score:
                    highest_score = score
                    best_category = cat
                    best_subcategory = sub

        # Fallback category if score is low
        if not best_category or highest_score < 1.0:
            if any(w in text_lower for w in ["road", "pothole", "tar", "asphalt", "bump", "footpath", "kerb"]):
                cat_match = next((c for c in self.categories if c["id"] == "road_damage"), self.categories[0] if self.categories else None)
            elif any(w in text_lower for w in ["garbage", "kachra", "waste", "trash", "dump", "bin", "litter"]):
                cat_match = next((c for c in self.categories if c["id"] == "solid_waste"), None)
            elif any(w in text_lower for w in ["light", "streetlight", "bulb", "dark", "electricity", "wire", "pole"]):
                cat_match = next((c for c in self.categories if c["id"] == "electricity"), None)
            elif any(w in text_lower for w in ["water", "pipe", "leak", "tap", "drinking", "drain", "cauvery"]):
                cat_match = next((c for c in self.categories if c["id"] == "water_supply"), None)
            elif any(w in text_lower for w in ["gutter", "manhole", "drainage", "flood", "waterlogging", "nalah"]):
                cat_match = next((c for c in self.categories if c["id"] == "storm_drainage"), None)
            else:
                cat_match = self.categories[0] if self.categories else None
            best_category = cat_match
            best_subcategory = best_category.get("subcategories", [{}])[0] if best_category else {}

        # Severity determination
        critical_triggers = CRITICAL_TRIGGERS
        high_triggers = [
            "deep pothole", "massive", "overflowing", "burst", "contaminated", "dirty water",
            "main road", "traffic jammed", "accident hazard", "urgent", "huge"
        ]
        low_triggers = ["minor", "small", "meter drip", "daytime light", "cosmetic"]

        if any(w in text_lower for w in critical_triggers):
            severity = "Critical"
        elif any(w in text_lower for w in high_triggers):
            severity = "High"
        elif any(w in text_lower for w in low_triggers):
            severity = "Low"
        elif best_subcategory and best_subcategory.get("severity"):
            severity = best_subcategory.get("severity")
        else:
            severity = best_category.get("default_priority", "Medium") if best_category else "Medium"

        # Generate title
        sub_name = best_subcategory.get("name", "Civic Issue") if best_subcategory else "Civic Issue"
        location = self.extract_location(text)
        if location:
            title = f"{sub_name} at {location}"
        else:
            title = sub_name

        category_name = best_category.get("name", "Pothole") if best_category else "Pothole"
        department_name = best_category.get("department", "Roads and Infrastructure") if best_category else "Roads and Infrastructure"
        sla_hours = best_subcategory.get("sla_hours") or (best_category.get("sla_hours", 48) if best_category else 48)

        return {
            "title": title,
            "category": category_name,
            "subcategory": sub_name,
            "department": department_name,
            "severity": severity,
            "sla_hours": sla_hours,
            "location": location or "",
            "confidence": round(min(0.98, max(0.65, highest_score / 6.0)), 2),
        }

    def _from_prediction(self, text: str, text_lower: str, prediction: Dict[str, Any]) -> Dict[str, Any]:
        """Build the classification from the trained classifier's answer."""
        cat = taxonomy.category(prediction["category"])
        # The data's priorities stop at high; a report describing immediate danger to
        # people is raised to Critical.
        if any(w in text_lower for w in CRITICAL_TRIGGERS):
            severity = "Critical"
        else:
            severity = taxonomy.SEVERITY_FOR_PRIORITY[prediction["priority"]]
        location = self.extract_location(text)
        return {
            "title": f"{cat['name']} at {location}" if location else cat["name"],
            "category": cat["name"],
            "subcategory": cat["name"],
            "department": cat["department"],
            "severity": severity,
            "sla_hours": cat["sla_hours"],
            "location": location or "",
            "confidence": round(prediction["confidence"], 2),
            "alternatives": [
                {"category": taxonomy.category(k)["name"], "confidence": p}
                for k, p in prediction["alternatives"]
            ],
        }

    def search_faqs(self, query: str) -> Optional[Dict[str, Any]]:
        query_vec = Counter(tokenize(query))
        best_faq = None
        best_sim = 0.0

        for faq in self.faqs:
            text_corpus = faq.get("question", "") + " " + " ".join(faq.get("keywords", []))
            faq_vec = Counter(tokenize(text_corpus))
            sim = cosine_similarity(query_vec, faq_vec)
            if sim > best_sim:
                best_sim = sim
                best_faq = faq

        if best_faq and best_sim >= 0.25:
            return {"faq": best_faq, "similarity": best_sim}
        return None

    def search_helpline(self, query: str) -> Optional[Dict[str, Any]]:
        q_lower = query.lower()
        for hl in self.helplines:
            name_lower = hl.get("name", "").lower()
            scope_lower = hl.get("scope", "").lower()
            if any(term in q_lower for term in ["helpline", "number", "call", "contact", "emergency", "phone"]):
                if (
                    any(t in q_lower for t in ["bescom", "power", "electric", "current", "wire"]) and "bescom" in name_lower
                    or any(t in q_lower for t in ["bwssb", "water", "sewage", "pipe"]) and "bwssb" in name_lower
                    or any(t in q_lower for t in ["bbmp", "municipal", "sahaaya", "garbage", "waste", "pothole"]) and "bbmp" in name_lower
                    or any(t in q_lower for t in ["police", "crime", "112"]) and "police" in name_lower
                    or any(t in q_lower for t in ["traffic", "jam", "signal"]) and "traffic" in name_lower
                    or any(t in q_lower for t in ["sakala", "delay", "officer", "charter"]) and "sakala" in name_lower
                ):
                    return hl
        return None

    def process_chat(
        self,
        message: str,
        active_draft: Optional[Dict[str, Any]] = None,
        incidents_context: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        text = message.strip()
        text_lower = text.lower()
        incidents = incidents_context or []

        # 1. Incident tracking request (e.g. INC-1042)
        inc_match = re.search(r"\bINC-\d+\b", text, re.IGNORECASE)
        if inc_match:
            inc_id = inc_match.group(0).upper()
            found = next((i for i in incidents if i.get("id") == inc_id), None)
            if found:
                status = found.get("status", "Pending")
                dept = found.get("dept", "Municipal Authority")
                pri = found.get("pri", "Medium")
                officer = found.get("officer")
                title = found.get("title", "Civic Incident")
                officer_text = f" Assigned to Field Officer **{officer}**." if officer else " Field dispatch in progress."

                reply = (
                    f"📋 **Incident Report Details for {inc_id}**\n\n"
                    f"- **Title:** {title}\n"
                    f"- **Status:** `{status}`\n"
                    f"- **Priority:** {pri}\n"
                    f"- **Department:** {dept}\n"
                    f"{officer_text}\n\n"
                    f"Would you like to track another incident or check expected SLA completion?"
                )
                return {
                    "reply": reply,
                    "intent": "track_status",
                    "action": "show_incident",
                    "data": {"incident": found},
                    "quick_replies": [f"View {inc_id} on Map", "Show My Open Reports", "Back to Assistance"],
                }
            else:
                return {
                    "reply": (
                        f"🔍 I checked the municipal registry but couldn't locate incident **{inc_id}**. "
                        "Please verify the number or ask me to list all your active reports."
                    ),
                    "intent": "track_status",
                    "action": "incident_not_found",
                    "quick_replies": ["Show My Reports", "Report New Issue", "BBMP Helplines"],
                }

        # 2. Track all my reports
        if any(p in text_lower for p in ["my report", "my complaint", "reports list", "track my", "status of all"]):
            my_inc = [i for i in incidents if i.get("mine")]
            if not my_inc:
                # If 'mine' key not explicitly set, show last few incidents
                my_inc = incidents[:3]
            open_count = len([i for i in my_inc if i.get("status") not in ["Resolved", "Closed"]])

            lines = [f"You have **{len(my_inc)} reports** registered, with **{open_count} currently active**:"]
            for i in my_inc[:4]:
                lines.append(f"• **{i.get('id')}**: *{i.get('title')}* — Status: `{i.get('status')}` ({i.get('pri')})")
            lines.append("\nYou can reply with any incident ID (e.g. `INC-1042`) for a granular progress update.")
            return {
                "reply": "\n".join(lines),
                "intent": "track_status",
                "action": "list_incidents",
                "quick_replies": [i.get("id") for i in my_inc[:3]] + ["Report New Issue"],
            }

        # 3. Handle active draft confirmation or cancellation
        if active_draft:
            # Positive confirmation
            if re.search(r"\b(yes|submit|confirm|proceed|ok|sure|kardo|ha|done|go ahead)\b", text_lower):
                return {
                    "reply": (
                        f"✅ **Report Confirmed!**\n\n"
                        f"Submitting **{active_draft.get('title')}** under the **{active_draft.get('dept', active_draft.get('category'))}** department. "
                        "The ticket is being registered with immediate GPS geo-tagging."
                    ),
                    "intent": "confirm_report",
                    "action": "submit_incident",
                    "draft": active_draft,
                    "quick_replies": ["Track Progress", "View on City Map", "Report Another Issue"],
                }
            # Negative / Cancel
            elif re.search(r"\b(no|cancel|discard|nah|stop|mat karo|cancel it)\b", text_lower):
                return {
                    "reply": "Draft discarded. Feel free to describe any other civic problem or ask for city helplines.",
                    "intent": "cancel_report",
                    "action": "clear_draft",
                    "quick_replies": ["Report Pothole", "Waste Issue", "Emergency Helplines"],
                }
            # The "Add Location" / "Change Location" buttons are not a location:
            # ask for one (the web app opens a location panel for these buttons).
            elif LOCATION_BUTTON.match(text):
                updated_draft = dict(active_draft)
                updated_draft["loc"] = ""
                updated_draft.pop("lat", None)
                updated_draft.pop("lng", None)
                return {
                    "reply": (
                        "📍 **Where is the problem?** Type a landmark or street "
                        "(e.g. *'near Metro Pillar 128'* or *'5th Cross Koramangala'*)."
                    ),
                    "intent": "report_issue",
                    "action": "draft_incident",
                    "draft": updated_draft,
                    "quick_replies": ["Add Location", "Discard"],
                }
            # Providing location for draft that was missing location
            elif not active_draft.get("loc"):
                loc = self.extract_location(text) or text.strip()
                updated_draft = dict(active_draft)
                updated_draft["loc"] = loc
                updated_draft["title"] = f"{updated_draft.get('cat', 'Civic Issue')} at {loc}"
                return {
                    "reply": (
                        f"📍 **Location recorded:** *{loc}*\n\n"
                        f"I have finalized the incident draft:\n"
                        f"- **Category:** {updated_draft.get('cat')}\n"
                        f"- **Severity:** {updated_draft.get('sev')}\n"
                        f"- **Department:** {updated_draft.get('dept')}\n"
                        f"- **Location:** {loc}\n\n"
                        "Would you like to **Submit** this report now?"
                    ),
                    "intent": "update_draft_location",
                    "action": "draft_incident",
                    "draft": updated_draft,
                    "quick_replies": ["Submit Report", "Change Location", "Discard"],
                }

        # 4. Emergency & Helplines query
        helpline_hit = self.search_helpline(text)
        if helpline_hit:
            return {
                "reply": (
                    f"📞 **{helpline_hit.get('name')}**\n\n"
                    f"- **Direct Number:** `{helpline_hit.get('number')}`\n"
                    f"- **Operational Hours:** {helpline_hit.get('hours')}\n"
                    f"- **Coverage:** {helpline_hit.get('scope')}\n\n"
                    "Tap to call or tell me if you'd like me to file a digital grievance report for this issue right away."
                ),
                "intent": "emergency_helpline",
                "action": "helpline_card",
                "data": {"helpline": helpline_hit},
                "quick_replies": ["All Helplines", "Report an Incident", "What is Sakala?"],
            }

        # If user asks for general helplines
        if any(w in text_lower for w in ["helpline", "emergency number", "control room", "toll free", "call authority", "contacts"]):
            lines = ["🚨 **Key Municipal & Emergency Helplines:**\n"]
            for h in self.helplines[:5]:
                lines.append(f"• **{h.get('number')}** — {h.get('name')} ({h.get('hours')})")
            lines.append("\nYou can report any of these issues directly through me for automated routing.")
            return {
                "reply": "\n".join(lines),
                "intent": "emergency_helpline",
                "action": "helpline_card",
                "data": {"helplines": self.helplines},
                "quick_replies": ["Report Issue", "Pothole SLA", "Track INC-1042"],
            }

        # 5. SLA / Timeline Query
        if any(w in text_lower for w in ["sla", "how long", "timeline", "resolution time", "how many days", "how much time", "sakala"]):
            for cat in self.categories:
                cat_name = cat.get("name", "").lower()
                dept_name = cat.get("department", "").lower()
                if cat_name in text_lower or dept_name in text_lower or any(
                    any(kw in text_lower for kw in sub.get("keywords", [])) for sub in cat.get("subcategories", [])
                ):
                    return {
                        "reply": (
                            f"⏱️ **Service Level Agreement (SLA) for {cat.get('name')} ({cat.get('department')} Dept):**\n\n"
                            f"• **Standard Resolution:** Within **{cat.get('sla_hours')} hours**\n"
                            f"• **Citizen Charter Policy:** {cat.get('sla_description')}\n\n"
                            "Reports exceeding statutory timelines are auto-escalated to the Ward Executive Engineer under Sakala standards."
                        ),
                        "intent": "check_sla",
                        "action": "sla_info",
                        "quick_replies": ["Report this issue", "All Department SLAs", "Helpline Contacts"],
                    }

        # 6. Citizen Charter FAQ match (Only when user asks an informational query or question)
        is_informational_query = any(w in text_lower for w in ["what", "how", "who", "where", "can i", "rules", "procedure", "guideline", "policy", "penalty", "fine", "?"])
        has_issue_statement = any(w in text_lower for w in ["there is", "found", "broken", "overflowing", "dead", "near", "at", "collapsed", "facing", "my area", "our street", "outside"])

        if is_informational_query and not has_issue_statement:
            faq_hit = self.search_faqs(text)
            if faq_hit:
                faq = faq_hit["faq"]
                return {
                    "reply": (
                        f"💡 **Municipal Citizen Charter Guidance:**\n\n"
                        f"{faq.get('answer')}"
                    ),
                    "intent": "citizen_faq",
                    "action": "faq_info",
                    "data": {"faq": faq},
                    "quick_replies": ["Report an Issue", "Check Incident Status", "Emergency Contacts"],
                }

        # 7. Greetings & Help
        if any(w in text_lower for w in ["hello", "hi", "hey", "namaste", "good morning", "good evening", "help"]):
            return {
                "reply": (
                    "👋 **Hello! I'm the CivicResolve Municipal AI Assistant.**\n\n"
                    "I am trained on city municipal charters, department SLAs, and automated grievance classification. Here is how I can assist you:\n\n"
                    "1. 🚨 **Report an Issue:** Tell me naturally (e.g., *'Huge pothole near Silk Board'* or *'Broken street light at 4th Main'*).\n"
                    "2. 🔍 **Track Progress:** Give me an ID like `INC-1042` or ask *'Show my active reports'*.\n"
                    "3. ⏱️ **Check SLAs & Bylaws:** Ask *'How long does pothole repair take?'* or *'Waste segregation rules'*\n"
                    "4. 📞 **Helplines:** Ask for BESCOM, BWSSB, or BBMP control room contacts.\n\n"
                    "What would you like to resolve today?"
                ),
                "intent": "greeting",
                "action": "greeting",
                "quick_replies": [
                    "🚨 Report Pothole",
                    "🗑️ Overflowing Waste",
                    "💡 Streetlight Dead",
                    "🚰 Water Pipeline Leak",
                    "🔍 Track INC-1042"
                ],
            }

        # 8. Civic Grievance Reporting (Intent recognition & Slot filling)
        grievance = self.classify_grievance(text)
        loc = grievance.get("location")

        draft = {
            "title": grievance["title"],
            "desc": text,
            "cat": grievance["category"],
            "dept": grievance["department"],
            "sev": grievance["severity"],
            "loc": loc or "",
            "sla_hours": grievance["sla_hours"],
            "confidence": grievance["confidence"],
        }

        if loc:
            reply = (
                f"📝 I've classified your issue as **{grievance['category']}** under the **{grievance['department']}** Department "
                f"with **{grievance['severity']} Priority** (SLA: {grievance['sla_hours']}h).\n\n"
                f"• **Location:** {loc}\n"
                f"• **Auto-Titled:** *{grievance['title']}*\n\n"
                "Would you like me to **Submit** this report now?"
            )
            quick_replies = ["Submit Report", "Change Location", "Discard"]
        else:
            reply = (
                f"📝 I've identified this as a **{grievance['category']}** problem for the **{grievance['department']}** Department "
                f"({grievance['severity']} Priority).\n\n"
                "📍 **Could you share the landmark or street location?** (e.g., *'near Metro Pillar 128'* or *'5th Cross Koramangala'*)"
            )
            quick_replies = ["Add Location", "Discard"]

        return {
            "reply": reply,
            "intent": "report_issue",
            "action": "draft_incident",
            "draft": draft,
            "quick_replies": quick_replies,
        }

    def load_custom_dataset(self, custom_data: Dict[str, Any]) -> Dict[str, Any]:
        """Allows hot-reloading user-provided custom datasets (categories, FAQs, or helplines)."""
        new_cats = custom_data.get("categories", [])
        new_faqs = custom_data.get("citizen_charter_faqs", custom_data.get("faqs", []))
        new_helplines = custom_data.get("helplines", [])
        new_intents = custom_data.get("training_intents", [])

        if new_cats:
            self.categories.extend(new_cats)
        if new_faqs:
            self.faqs.extend(new_faqs)
        if new_helplines:
            self.helplines.extend(new_helplines)
        if new_intents:
            self.training_intents.extend(new_intents)

        return self.get_stats()

# Global singleton instance
ai_engine = LocalCivicAIEngine()
