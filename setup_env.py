import os
import getpass


def setup_env():
    lia_url = input("Coloque o LIA_URL: ").strip()
    llm_api_key = input("Coloque a LLM_API_KEY: ").strip()

    with open('.env', 'w') as f:
        f.write(f"LIA_URL={lia_url}\n")
        f.write(f"LLM_API_KEY={llm_api_key}\n")

    print("Arquivo .env criado! (@^0^@)/ ")


if __name__ == "__main__":
    setup_env()