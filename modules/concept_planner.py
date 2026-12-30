import json
from typing import Any, Dict, Optional, Tuple

from engine.model_router import ModelRouter


class ConceptPlanner:
    def __init__(self, router: Optional[ModelRouter] = None) -> None:
        self.router = router or ModelRouter()

    def generate_proposals(
        self,
        plan_data: Dict[str, Any],
        project_name: str,
        location: str = "India",
        provider_id: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], str]:
        """Returns (proposal_dict, source_label)."""
        rooms = plan_data.get("rooms", [])
        total_area = float(plan_data.get("total_area", 0) or 0)
        if total_area <= 0:
            total_area = round(
                sum(float(r.get("width", 0)) * float(r.get("height", 0)) for r in rooms), 1
            )

        compact_plan = {
            "project_name": project_name,
            "location": location,
            "total_area_sqm": total_area,
            "total_area_sqft": round(total_area * 10.7639, 1),
            "rooms": [
                {"name": r.get("name"), "width_m": r.get("width"), "height_m": r.get("height")}
                for r in rooms
            ],
            "wall_count": len(plan_data.get("walls", [])),
            "door_count": len(plan_data.get("doors", [])),
            "window_count": len(plan_data.get("windows", [])),
        }

        prompt = f"""
You are an experienced residential architect. Based on this extracted floor plan data:
{json.dumps(compact_plan, indent=2)}

Return ONLY a valid JSON object with this exact schema:
{{
  "executive_summary": "3-4 concise sentences summarizing layout strengths, circulation, and natural light.",
  "design_recommendations": ["3 to 5 specific architectural or ventilation observations"],
  "options": [
    {{
      "id": "opt_economy",
      "title": "Option 1: Economy Functional",
      "style_tag": "Practical Contemporary",
      "wall_height_m": 3.0,
      "exterior_wall_thickness_m": 0.23,
      "interior_wall_thickness_m": 0.12,
      "floor_thickness_m": 0.15,
      "finish_tier": "Economy",
      "estimated_rate_per_sqft_inr": 1950,
      "facade_palette": "Warm plaster with clean grey bands",
      "highlights": ["3 concise highlights"],
      "tradeoffs": "1 brief tradeoff"
    }},
    {{
      "id": "opt_modern",
      "title": "Option 2: Modern Elevated",
      "style_tag": "Contemporary Urban Villa",
      "wall_height_m": 3.2,
      "exterior_wall_thickness_m": 0.23,
      "interior_wall_thickness_m": 0.12,
      "floor_thickness_m": 0.15,
      "finish_tier": "Standard",
      "estimated_rate_per_sqft_inr": 2450,
      "facade_palette": "Off-white stucco, charcoal aluminum frames, wood accents",
      "highlights": ["3 concise highlights"],
      "tradeoffs": "1 brief tradeoff"
    }},
    {{
      "id": "opt_heritage",
      "title": "Option 3: Signature Courtyard Heritage",
      "style_tag": "Heritage Brick & Stone",
      "wall_height_m": 3.45,
      "exterior_wall_thickness_m": 0.25,
      "interior_wall_thickness_m": 0.15,
      "floor_thickness_m": 0.18,
      "finish_tier": "Premium",
      "estimated_rate_per_sqft_inr": 3100,
      "facade_palette": "Exposed heritage red brick, carved stone, warm brass/jali accents",
      "highlights": ["3 concise highlights"],
      "tradeoffs": "1 brief tradeoff"
    }}
  ]
}}
Tailor the summary, recommendations, and option highlights directly to the actual rooms in the plan.
""".strip()

        try:
            result, pid, mdl = self.router.generate_json(
                prompt=prompt,
                system_prompt="Return strict valid JSON only. No markdown fences or prose outside JSON.",
                task="planning",
                provider_id=provider_id,
                model=model,
            )
            if isinstance(result, dict) and isinstance(result.get("options"), list) and result["options"]:
                return result, f"{pid} / {mdl}"
        except Exception as exc:
            print(f"[WARN] LLM proposal generation fell back to deterministic defaults: {exc}")

        return self._fallback_proposals(compact_plan), "Local Deterministic Fallback"

    @staticmethod
    def _fallback_proposals(compact_plan: Dict[str, Any]) -> Dict[str, Any]:
        area_m2 = compact_plan["total_area_sqm"]
        area_ft2 = compact_plan["total_area_sqft"]
        room_names = [r["name"] for r in compact_plan["rooms"] if r.get("name")]
        return {
            "executive_summary": (
                f"This plan covers approximately {area_m2:.1f} m² ({area_ft2:.0f} sq.ft) across "
                f"{len(room_names)} identified spaces ({', '.join(room_names[:5])}). "
                "Select one of the three build tiers below to set ceiling height, wall thickness, and finish direction."
            ),
            "design_recommendations": [
                "Verify wet-area adjacency (kitchen and bathrooms) to minimize plumbing runs.",
                "Align window lintels at 2.1 m across facades for a clean elevation band.",
                "Confirm plot setbacks and cross-ventilation before structural drafting.",
            ],
            "options": [
                {
                    "id": "opt_economy",
                    "title": "Option 1: Economy Functional",
                    "style_tag": "Practical Contemporary",
                    "wall_height_m": 3.0,
                    "exterior_wall_thickness_m": 0.23,
                    "interior_wall_thickness_m": 0.12,
                    "floor_thickness_m": 0.15,
                    "finish_tier": "Economy",
                    "estimated_rate_per_sqft_inr": 1950,
                    "facade_palette": "Warm cream plaster with slate bands",
                    "highlights": [
                        "Standard 3.0 m clear height optimizes concrete & plaster cost",
                        "Simple rectangular massing reduces shuttering waste",
                        "Standard window and door openings for fast procurement",
                    ],
                    "tradeoffs": "Minimal architectural projections and basic finish allowance.",
                },
                {
                    "id": "opt_modern",
                    "title": "Option 2: Modern Elevated",
                    "style_tag": "Contemporary Villa",
                    "wall_height_m": 3.2,
                    "exterior_wall_thickness_m": 0.23,
                    "interior_wall_thickness_m": 0.12,
                    "floor_thickness_m": 0.15,
                    "finish_tier": "Standard",
                    "estimated_rate_per_sqft_inr": 2450,
                    "facade_palette": "Off-white stucco, dark aluminum glazing, warm wood soffits",
                    "highlights": [
                        "3.2 m floor height gives airier living spaces and ceiling clearance",
                        "Balanced daylighting with dark-framed fenestration",
                        "Mid-tier vitrified flooring and concealed electrical/plumbing spec",
                    ],
                    "tradeoffs": "Moderate cost increase (~25%) over economy construction.",
                },
                {
                    "id": "opt_heritage",
                    "title": "Option 3: Signature Courtyard Heritage",
                    "style_tag": "Heritage Brick & Stone",
                    "wall_height_m": 3.45,
                    "exterior_wall_thickness_m": 0.25,
                    "interior_wall_thickness_m": 0.15,
                    "floor_thickness_m": 0.18,
                    "finish_tier": "Premium",
                    "estimated_rate_per_sqft_inr": 3100,
                    "facade_palette": "Exposed red brick, carved stone trim, gold/brass lattice accents",
                    "highlights": [
                        "3.45 m grand volume for passive thermal cooling",
                        "Thicker masonry walls improve acoustic and heat insulation",
                        "Distinctive heritage elevation with stone/jali feature potential",
                    ],
                    "tradeoffs": "Requires skilled masonry labor and longer execution timeline.",
                },
            ],
        }
