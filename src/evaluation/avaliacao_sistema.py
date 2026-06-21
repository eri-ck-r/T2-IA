# src/evaluation/avaliacao_sistema.py
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from openai import OpenAI
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE_DIR / "src"))

try:
    from rag.retriever import recuperar_hibrido
except Exception as e:
    print(f"Erro ao carregar indices RAG: {e}")
    print("Execute 'python src/rag/ingest.py' antes de continuar.")
    sys.exit(1)

from utils.interceptor import log_tool_call

load_dotenv()
LIA_URL = os.getenv("LIA_URL")
LLM_API_KEY = os.getenv("LLM_API_KEY")

client = OpenAI(base_url=LIA_URL, api_key=LLM_API_KEY)
MODEL = "Qwen/Qwen2.5-14B-Instruct-AWQ"

DB_PATH = BASE_DIR / "database"

CLASSIFICACOES = {
    "1": "correta",
    "2": "parcialmente correta",
    "3": "incorreta",
}


def pedir_numero_perguntas() -> int:
    while True:
        try:
            n = int(input("Quantas perguntas deseja avaliar? (minimo 10): ").strip())
            if n >= 10:
                return n
            print("O minimo e 10 perguntas.")
        except ValueError:
            print("Digite um numero inteiro.")


def pedir_classificacao() -> str:
    while True:
        escolha = input("\nClassificacao: [1] Correta  [2] Parcialmente Correta  [3] Incorreta\nEscolha: ").strip()
        if escolha in CLASSIFICACOES:
            return CLASSIFICACOES[escolha]
        print("Opcao invalida. Digite 1, 2 ou 3.")


@log_tool_call
def avaliar_sistema() -> str:
    print("\n" + "=" * 60)
    print("  AVALIACAO DO SISTEMA JARVIS")
    print("=" * 60)

    total = pedir_numero_perguntas()
    resultados = []

    for i in range(total):
        print(f"\n{'-' * 60}")
        print(f"  PERGUNTA {i + 1}/{total}")
        print(f"{'-' * 60}")

        pergunta = input(f"Pergunta {i + 1}: ").strip()
        if not pergunta:
            print("Pergunta vazia, pulando.")
            continue

        print("\n[Buscando documentos...]")
        docs = recuperar_hibrido(pergunta, k=3)
        print(f"\nDocumentos recuperados:\n{docs}")

        print("\n[Consultando JARVIS...]")
        prompt = (
            f"Voce e o JARVIS, um assistente academico. "
            f"Responda a pergunta abaixo com base nos trechos fornecidos.\n\n"
            f"Trechos recuperados:\n{docs}\n\n"
            f"Pergunta: {pergunta}\n\n"
            f"Responda em portugues, de forma clara e objetiva."
        )

        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": prompt}],
            )
            resposta = response.choices[0].message.content.strip()
        except Exception as e:
            resposta = f"Erro ao consultar LLM: {e}"

        print(f"\nResposta do JARVIS:\n{resposta}")

        classificacao = pedir_classificacao()
        print(f"Classificado como: {classificacao.upper()}")

        resultados.append({
            "numero": i + 1,
            "pergunta": pergunta,
            "documentos_recuperados": docs,
            "resposta": resposta,
            "classificacao": classificacao,
        })

    corretas = sum(1 for r in resultados if r["classificacao"] == "correta")
    parciais = sum(1 for r in resultados if r["classificacao"] == "parcialmente correta")
    incorretas = sum(1 for r in resultados if r["classificacao"] == "incorreta")

    print(f"\n{'=' * 60}")
    print("  RESUMO DA AVALIACAO")
    print(f"{'=' * 60}")
    print(f"  Total de perguntas    : {len(resultados)}")
    print(f"  Corretas              : {corretas}")
    print(f"  Parcialmente corretas : {parciais}")
    print(f"  Incorretas            : {incorretas}")
    print(f"{'=' * 60}")

    agora = datetime.now()
    nome_arquivo = f"avaliacao_{agora.strftime('%Y%m%d_%H%M%S')}.json"
    caminho = DB_PATH / nome_arquivo

    output = {
        "data_avaliacao": agora.isoformat(),
        "total_perguntas": len(resultados),
        "resumo": {
            "corretas": corretas,
            "parcialmente_corretas": parciais,
            "incorretas": incorretas,
        },
        "resultados": resultados,
    }

    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"\nResultados salvos em: {caminho}")
    return f"Avaliacao concluida: {corretas}/{len(resultados)} corretas. Arquivo: {nome_arquivo}"


if __name__ == "__main__":
    avaliar_sistema()
