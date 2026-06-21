import os
import getpass


def setup_env():
    lia_url = input("Enter LIA_URL: ").strip()
    llm_api_key = input("Enter LLM_API_KEY (hidden): ").strip()

    with open('.env', 'w') as f:
        f.write(f"LIA_URL={lia_url}\n")
        f.write(f"LLM_API_KEY={llm_api_key}\n")

    print("✓ .env file created successfully!")


if __name__ == "__main__":
    setup_env()