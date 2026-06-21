# api.py — JARVIS FastAPI Backend

# Para rodar na rede local: python api.py
# Ou com reload:            uvicorn api:app --host 0.0.0.0 --port 8000 --reload

import json
import os
import re
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import List
from openai import OpenAI
from dotenv import load_dotenv
from datetime import datetime


BASE_DIR = Path(__file__).resolve().parent
sys.path.append(str(BASE_DIR / "src"))

from tools.rag_tool import buscar_material_rag
from tools.tasks_tool import adicionar_tarefa, listar_tarefas, remover_tarefa, editar_tarefa
from tools.learning_tool import iniciar_quiz
from tools.agenda_tool import adicionar_evento_agenda, consultar_agenda, remover_evento_agenda, editar_evento_agenda
from tools.study_planner_tool import gerar_plano_estudo
from tools.error_analysis_tool import analisar_erros


load_dotenv()
LIA_URL = os.getenv("LIA_URL")
LLM_API_KEY = os.getenv("LLM_API_KEY")

client = OpenAI(base_url=LIA_URL, api_key=LLM_API_KEY)

# Registro  de ferramentas
available_functions = {
    "buscar_material_rag": buscar_material_rag,
    "listar_tarefas": listar_tarefas,
    "adicionar_tarefa": adicionar_tarefa,
    "iniciar_quiz": iniciar_quiz,
    "remover_tarefa": remover_tarefa,
    "editar_tarefa": editar_tarefa,
    "adicionar_evento_agenda": adicionar_evento_agenda,
    "consultar_agenda": consultar_agenda,
    "remover_evento_agenda": remover_evento_agenda,
    "editar_evento_agenda": editar_evento_agenda,
    "gerar_plano_estudo": gerar_plano_estudo,
    "analisar_erros": analisar_erros,
}

SYSTEM_PROMPT = """Você é o JARVIS, um assistente acadêmico. 
    Você tem acesso às seguintes ferramentas:
    0: {"tool_call": "buscar_material_rag", "args": {"query": "pergunta"}}
    1: {"tool_call": "listar_tarefas", "args": {}}
    2: {"tool_call": "adicionar_tarefa", "args": {"descricao": "texto da tarefa"}}
    3: {"tool_call": "iniciar_quiz", "args": {}}
    4: {"tool_call": "remover_tarefa", "args": {"task_id": numero_do_id}}
    5: {"tool_call": "editar_tarefa", "args": {"task_id": numero_do_id, "nova_descricao": "novo texto opcional", "novo_status": "concluida ou pendente opcional"}}
    6: {"tool_call": "adicionar_evento_agenda", "args": {"titulo": "nome", "data_hora": "YYYY-MM-DD HH:MM", "tipo": "aula ou prova", "descricao": "texto"}}
    7: {"tool_call": "consultar_agenda", "args": {"dias": numero_de_dias}}
    8: {"tool_call": "remover_evento_agenda", "args": {"evento_id": numero_do_id}}
    9: {"tool_call": "editar_evento_agenda", "args": {"evento_id": numero_do_id, "novo_titulo": "opcional", "nova_data_hora": "YYYY-MM-DD HH:MM opcional", "novo_tipo": "aula ou prova opcional", "nova_descricao": "opcional"}}
    10: {"tool_call": "gerar_plano_estudo", "args": {"tema": "assunto ou nome da prova", "dias": numero_de_dias}}
    11: {"tool_call": "analisar_erros", "args": {}}

    Se o usuário pedir para ser testado, revisar a matéria ou fazer uma pergunta de estudo, use a ferramenta iniciar_quiz.
    Se o usuário pedir um plano de estudos, o que priorizar, como se preparar para uma prova ou o que estudar hoje/esta semana, use a ferramenta gerar_plano_estudo com o tema mencionado e o número de dias adequado.
    Se o usuário pedir para adicionar uma nova tarefa, use a ferramenta adicionar_tarefa.
    Se o usuário pedir para editar a descrição ou status de uma tarefa, use a ferramenta editar_tarefa.
    Se o usuário pedir para remover uma tarefa, use a ferramenta remover_tarefa.
    Se o usuário pedir para analisar erros, ver problemas recentes, diagnosticar falhas do sistema ou entender por que uma ferramenta falhou, use a ferramenta analisar_erros.
    Se você precisar usar uma ferramenta para responder ao usuário, você DEVE responder APENAS com o formato JSON da ferramenta escolhida e nenhum outro texto.
    Se não precisar de ferramentas, responda normalmente em português."""

hoje = datetime.today().strftime('%Y-%m-%d')
dia_da_semana = datetime.today().strftime('%A')
SYSTEM_PROMPT += f" Além disso, o dia de hoje é {hoje}, {dia_da_semana}"

# Parte da interface web que o Claude fez
# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(title="JARVIS API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], 
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve the chat UI at /chat if the folder exists
chat_dir = BASE_DIR / "chat"
if chat_dir.exists():
    app.mount("/chat", StaticFiles(directory=str(chat_dir), html=True), name="chat")


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------
class Message(BaseModel):
    role: str       # "user" or "assistant"
    content: str

class ChatRequest(BaseModel):
    message: str
    history: List[Message] = []

class ChatResponse(BaseModel):
    response: str
    tool_calls_made: List[str] = []  # Names of tools that were called, for the UI


#Lógica do agente, extraída do src/agent/main.py (caso queira rodar no terminal, executa aquele ao invés desse)
def rodar_agente(user_message: str, history: List[Message]) -> dict:
    """
    Processa uma rodada do usuário através do loop do agente JARVIS.
    Retorna a resposta final em texto e uma lista de nomes de ferramentas chamadas.
    """

    # Construir a lista de mensagens: sistema + histórico + nova mensagem do usuário
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for msg in history:
        messages.append({"role": msg.role, "content": msg.content})
    messages.append({"role": "user", "content": user_message})

    ferramentas_chamadas = []
    MAX_TOOL_ITERATIONS = 5  # Limite de segurança para evitar loops infinitos

    for _ in range(MAX_TOOL_ITERATIONS):
        response = client.chat.completions.create(
            model="Qwen/Qwen2.5-14B-Instruct-AWQ",
            messages=messages,
        )
        response_text = response.choices[0].message.content.strip()

        # Verificar se o modelo deseja chamar uma ferramenta
        json_match = re.search(r'\{.*"tool_call".*}', response_text, re.DOTALL)

        if json_match:
            try:
                tool_data = json.loads(json_match.group(0))
                func_name = tool_data.get("tool_call")
                args = tool_data.get("args", {})

                func_to_call = available_functions.get(func_name)
                if func_to_call:
                    tool_output = func_to_call(**args)
                    ferramentas_chamadas.append(func_name)
                else:
                    tool_output = f"Erro: ferramenta '{func_name}' não encontrada."

            except json.JSONDecodeError:
                tool_output = "Erro: formato JSON inválido na chamada de ferramenta."

            # Alimentar o resultado do tool calling na conversa
            messages.append({"role": "assistant", "content": response_text})
            messages.append({
                "role": "user",
                "content": (
                    f"Resultado da ferramenta: {tool_output}\n"
                    "Se precisar usar mais uma ferramenta, envie apenas o novo JSON. "
                    "Se já terminou todas as ações, dê a resposta final em português."
                ),
            })

        else:
            # Sem nenhum tool call
            return {"response": response_text, "tool_calls_made": ferramentas_chamadas}

    # Caso tenha atingido o limite de iterações
    return {
        "response": "Desculpe, não consegui processar sua solicitação. Tente novamente.",
        "tool_calls_made": ferramentas_chamadas,
    }


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get("/")
def root():
    return {"status": "JARVIS online", "docs": "/docs"}


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    result = rodar_agente(request.message, request.history)
    return ChatResponse(
        response=result["response"],
        tool_calls_made=result["tool_calls_made"],
    )


@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)
