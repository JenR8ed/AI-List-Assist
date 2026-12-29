"""
AI Conversation Orchestrator
Manages progressive questioning to gather missing listing details.
"""

from typing import Dict, List, Optional, Any
from shared.models import ConversationState, NextPrompt, PromptOption
import uuid
import re


def _contains_oversized_integer(value: str) -> bool:
    digit_count = 0
    for character in value:
        if "0" <= character <= "9":
            digit_count += 1
            if digit_count > 8:
                return True
        else:
            digit_count = 0
    return False


class ConversationOrchestrator:
    """Orchestrates AI-driven conversation to gather listing information."""
    
    # Required fields for eBay listing
    REQUIRED_FIELDS = [
        "item_name",
        "condition",
        "price",
        "category"
    ]
    
    # Optional but valuable fields
    OPTIONAL_FIELDS = [
        "brand",
        "model",
        "dimensions",
        "weight",
        "color",
        "material",
        "is_complete",
        "has_box",
        "has_manual",
        "functional_issues",
        "visible_damage",
        "age",
        "purchase_date"
    ]
    
    MAX_FIELD_ATTEMPTS = 2
    FIELD_OPTIONS = {
        "condition": ["New", "Used", "Seller refurbished", "For parts or not working"],
        "is_complete": [True, False], "has_box": [True, False], "has_manual": [True, False],
    }

    def __init__(self, category_service=None):
        self.sessions: Dict[str, ConversationState] = {}
        self.category_service = category_service
    
    def start_conversation(self, item_id: str, initial_data: Dict[str, Any], suggested_fields: Optional[Dict[str, Any]] = None) -> ConversationState:
        """
        Start a new conversation session for an item.
        
        Args:
            item_id: Unique item identifier
            initial_data: Known data from vision/valuation
        
        Returns:
            ConversationState with first question
        """
        session_id = str(uuid.uuid4())
        
        # Determine what we know and what we need
        known_fields = {k: v for k, v in initial_data.items() if v is not None}
        unknown_fields = self._determine_unknown_fields(known_fields)
        
        state = ConversationState(
            session_id=session_id, item_id=item_id, known_fields=known_fields,
            unknown_fields=unknown_fields, suggested_fields=dict(suggested_fields or {}))
        self._load_required_aspects(state)
        self._refresh(state)
        state.current_question = self._generate_question(state)
        state.questions_asked.append(state.current_question)
        self._set_next_prompt(state)
        
        self.sessions[session_id] = state
        return state
    
    def process_answer(self, session_id: str, answer: str) -> ConversationState:
        if session_id not in self.sessions:
            raise ValueError(f"Session {session_id} not found")
        state = self.sessions[session_id]
        active = state.next_prompt.field if state.next_prompt else None
        extracted = self._extract_info_from_answer(state.current_question or "", answer)
        if not extracted and active and active not in self.FIELD_OPTIONS and answer and answer.strip():
            # Plain text for non-regex open fields (category, brand, aspects, ...)
            extracted = {active: answer.strip()}
        if extracted:
            state.known_fields.update(extracted)
            for f in extracted: state.attempts.pop(f, None)
            if any(f in ("category", "category_id") for f in extracted):
                self._load_required_aspects(state)
        elif active:
            state.attempts[active] = state.attempts.get(active, 0) + 1
        self._refresh(state)
        if self._has_sufficient_data(state):
            state.is_complete = True; state.current_question = None; state.next_prompt = None
        else:
            state.current_question = self._generate_question(state)
            state.questions_asked.append(state.current_question)
            self._set_next_prompt(state)
            if active and state.next_prompt and state.next_prompt.field == active and state.attempts.get(active, 0) >= self.MAX_FIELD_ATTEMPTS:
                state.next_prompt.manual_fallback = True
        return state

    def accept_selection(self, session_id: str, field_name: str, value: Any) -> ConversationState:
        if session_id not in self.sessions: raise ValueError(f"Session {session_id} not found")
        state = self.sessions[session_id]
        if field_name == "price":
            try: value = float(value)
            except (TypeError, ValueError): raise ValueError("price must be a positive number")
            if value <= 0: raise ValueError("price must be greater than 0")
        elif isinstance(value, str): value = value.strip()
        state.known_fields[field_name] = value
        state.attempts.pop(field_name, None)
        if field_name in state.skipped_fields: state.skipped_fields.remove(field_name)
        if field_name in ("category", "category_id"): self._load_required_aspects(state)
        self._refresh(state); self._advance(state); return state

    def skip_field(self, session_id: str, field_name: str) -> ConversationState:
        if session_id not in self.sessions: raise ValueError(f"Session {session_id} not found")
        state = self.sessions[session_id]
        if field_name in self.REQUIRED_FIELDS or field_name in [a["name"] for a in state.required_aspects]:
            raise ValueError(f"Cannot skip required field: {field_name}")
        if field_name not in state.skipped_fields: state.skipped_fields.append(field_name)
        self._refresh(state); self._advance(state); return state

    def build_draft_payload(self, session_id: str) -> Dict[str, Any]:
        if session_id not in self.sessions: raise ValueError(f"Session {session_id} not found")
        state = self.sessions[session_id]; self._refresh(state)
        return {"status": "draft", "session_id": session_id, "item_id": state.item_id,
                "fields": dict(state.known_fields), "missing_required": list(state.missing_required),
                "draft_ready": state.draft_ready, "confidence": state.confidence}

    def _advance(self, state):
        if self._has_sufficient_data(state):
            state.is_complete = True; state.current_question = None; state.next_prompt = None
        else:
            state.is_complete = False
            state.current_question = self._generate_question(state)
            state.questions_asked.append(state.current_question); self._set_next_prompt(state)

    def _load_required_aspects(self, state):
        state.required_aspects = []
        cid = state.known_fields.get("category_id") or state.known_fields.get("category")
        if not cid or not self.category_service: return
        try: raw = self.category_service.get_category_aspects(str(cid)) or {}
        except Exception: return
        items = raw.get("required", []) if isinstance(raw, dict) else raw
        for a in items or []:
            if isinstance(a, str): state.required_aspects.append({"name": a, "input_mode": "FREETEXT", "allowed_values": []})
            elif isinstance(a, dict) and a.get("name"):
                state.required_aspects.append({"name": a["name"],
                    "input_mode": a.get("input_mode", a.get("mode", "FREETEXT")),
                    "allowed_values": a.get("allowed_values", a.get("values", [])) or []})

    def _missing_required(self, state):
        req = list(self.REQUIRED_FIELDS) + [a["name"] for a in state.required_aspects]
        return [f for f in req if f not in state.known_fields]

    def _refresh(self, state):
        state.unknown_fields = [f for f in self._determine_unknown_fields(state.known_fields) if f not in state.skipped_fields]
        state.missing_required = self._missing_required(state)
        state.draft_ready = len(state.missing_required) == 0
        state.confidence = self._calculate_confidence(state.known_fields, state)

    def _active_field(self, state):
        # Required first (incl. aspects), then priority optional, then rest
        for f in self.REQUIRED_FIELDS:
            if f in state.missing_required: return f
        for a in state.required_aspects:
            if a["name"] in state.missing_required: return a["name"]
        for f in ["condition","functional_issues","visible_damage","is_complete","has_box","dimensions","weight"]:
            if f in state.unknown_fields: return f
        return state.unknown_fields[0] if state.unknown_fields else None

    def _set_next_prompt(self, state):
        f = self._active_field(state)
        if not f: state.next_prompt = None; return
        aspect = next((a for a in state.required_aspects if a["name"] == f), None)
        required = f in self.REQUIRED_FIELDS or aspect is not None
        vals = (aspect or {}).get("allowed_values") or self.FIELD_OPTIONS.get(f, [])
        input_type = "select" if vals else ("number" if f == "price" else "text")
        state.next_prompt = NextPrompt(field=f, label=f.replace("_", " ").title(),
            input_type=input_type, required=required,
            question=self._create_question_for_field(f, state),
            options=[PromptOption(value=v, label=str(v)) for v in vals],
            suggested_value=state.suggested_fields.get(f), skip_allowed=not required,
            manual_fallback=state.attempts.get(f, 0) >= self.MAX_FIELD_ATTEMPTS)
        state.current_question = state.next_prompt.question

    def get_state(self, session_id: str) -> Optional[ConversationState]:
        """Get current conversation state."""
        return self.sessions.get(session_id)
    
    def _determine_unknown_fields(self, known_fields: Dict[str, Any]) -> List[str]:
        """Determine which fields are still unknown."""
        all_fields = set(self.REQUIRED_FIELDS + self.OPTIONAL_FIELDS)
        known = set(known_fields.keys())
        return sorted(list(all_fields - known))
    
    def _calculate_confidence(self, known_fields: Dict[str, Any], state: Optional[ConversationState] = None) -> float:
        req = list(self.REQUIRED_FIELDS) + ([a["name"] for a in state.required_aspects] if state else [])
        required_score = (sum(1 for f in req if f in known_fields) / len(req) * 0.7) if req else 0.7
        optional = [f for f in self.OPTIONAL_FIELDS if not state or f not in state.skipped_fields]
        optional_score = (sum(1 for f in optional if f in known_fields) / len(optional) * 0.3) if optional else 0.3
        return min(1.0, required_score + optional_score)

    def _has_sufficient_data(self, state: ConversationState) -> bool:
        """Check if we have enough data to create a listing."""
        # Must have all required fields
        if self._missing_required(state):
            return False
        
        # Should have at least 60% confidence
        return state.confidence >= 0.6
    
    def _generate_question(self, state: ConversationState) -> str:
        f = self._active_field(state)
        return self._create_question_for_field(f, state) if f else "Is there anything else you'd like to add about this item?"

    def _create_question_for_field(self, field: str, state: ConversationState) -> str:
        """Create a natural language question for a specific field."""
        item_name = state.known_fields.get("item_name", "this item")
        
        questions = {
            "condition": f"What condition is {item_name} in? (New, Used, For parts, etc.)",
            "functional_issues": f"Does {item_name} have any functional issues?",
            "visible_damage": f"Are there any visible scratches, dents, or damage on {item_name}?",
            "is_complete": f"Is {item_name} complete with all original parts?",
            "has_box": f"Do you have the original box or packaging for {item_name}?",
            "has_manual": f"Do you have the instruction manual for {item_name}?",
            "dimensions": f"What are the dimensions of {item_name}? (length x width x height)",
            "weight": f"What is the approximate weight of {item_name}?",
            "color": f"What color is {item_name}?",
            "material": f"What material is {item_name} made of?",
            "age": f"Approximately how old is {item_name}?",
            "price": f"What price would you like to list {item_name} for?",
            "category": f"What category does {item_name} belong to?",
        }
        
        return questions.get(field, f"Tell me about {field} for {item_name}.")
    
    def _extract_info_from_answer(self, question: str, answer: str) -> Dict[str, Any]:
        """Extract structured information from user's answer."""
        extracted = {}
        answer_lower = answer.lower()
        
        # Condition detection
        if "condition" in question.lower():
            if "new" in answer_lower:
                extracted["condition"] = "New"
            elif "used" in answer_lower:
                extracted["condition"] = "Used"
            elif "refurbished" in answer_lower:
                extracted["condition"] = "Seller refurbished"
            elif "parts" in answer_lower or "not working" in answer_lower:
                extracted["condition"] = "For parts or not working"
        
        # Boolean fields
        yes_no_fields = {
            "functional_issues": ["issue", "problem", "broken", "not work"],
            "visible_damage": ["damage", "scratch", "dent", "crack"],
            "is_complete": ["complete", "all parts"],
            "has_box": ["box", "packaging"],
            "has_manual": ["manual", "instructions"]
        }
        
        for field, keywords in yes_no_fields.items():
            if any(kw in question.lower() for kw in keywords):
                # Use regex with word boundaries to avoid matching "no" in "not" or "have" in "don't have"
                if re.search(r'\b(no|nope|don\'t|dont)\b', answer_lower):
                    extracted[field] = False
                elif re.search(r'\b(yes|yep|yeah|have|do)\b', answer_lower):
                    extracted[field] = True
        
        # Dimensions
        if "dimension" in question.lower():
            # Extract dimensions like "12x8x3" or "12 x 8 x 3"
            dimension_pattern = (
                r'(?<![0-9])([0-9]{1,8})\s*x\s*'
                r'([0-9]{1,8})\s*x\s*([0-9]{1,8})(?![0-9])'
            )
            dim_match = re.search(
                dimension_pattern, answer
            )
            if dim_match:
                extracted["dimensions"] = f"{dim_match.group(1)} x {dim_match.group(2)} x {dim_match.group(3)}"
        
        # Weight
        if "weight" in question.lower():
            weight_pattern = (
                r'(?<![0-9])([0-9]{1,8}(?:\.[0-9]{1,6})?)\s*'
                r'(lbs?|pounds?|kgs?|kilograms?|oz|ounces?)\b'
            )
            weight_match = re.search(
                weight_pattern, answer_lower
            )
            if weight_match:
                extracted["weight"] = f"{weight_match.group(1)} {weight_match.group(2)}"
        
        # Price
        if "price" in question.lower():
            price_match = re.search(r'\$?(\d+(?:\.\d{2})?)', answer)
            if price_match:
                extracted["price"] = float(price_match.group(1))
        
        # Dimensions (fallback/alternative)
        if "dimension" in question.lower() and "dimensions" not in extracted:
            numbers = []
            if not _contains_oversized_integer(answer):
                numbers = re.findall(
                    r'(?<![0-9])([0-9]{1,8}(?:\.[0-9]{1,8})?)(?![0-9])',
                    answer,
                )
            if len(numbers) >= 2:
                extracted["dimensions"] = " x ".join(numbers[:3])
        
        return extracted
