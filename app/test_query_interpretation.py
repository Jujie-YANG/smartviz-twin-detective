import argparse
import json

from app.agents.query_interpretation import QueryInterpretationAgent


def to_dict(model_obj):
    return model_obj.model_dump() if hasattr(model_obj, "model_dump") else model_obj.dict()


def main():
    parser = argparse.ArgumentParser(description="Minimal local test for LLM-powered Agent 1.")
    parser.add_argument(
        "--question",
        action="append",
        help="Question to parse. Pass multiple times for multiple questions.",
    )
    args = parser.parse_args()

    questions = args.question or [
        "busiest room in April 2025",
        "room with highest CO2",
        "room with highest humidity",
        "room with highest people count",
    ]

    agent = QueryInterpretationAgent()
    print("OPENAI_API_KEY loaded: YES")
    print(f"Questions to test: {len(questions)}")

    for idx, question in enumerate(questions, start=1):
        print("\n" + "=" * 80)
        print(f"Question {idx}: {question}")
        intent = agent.parse_question(question)
        print("Parsed intent:")
        print(json.dumps(to_dict(intent), indent=2))


if __name__ == "__main__":
    main()
