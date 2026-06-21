import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from utils.interceptor import log_tool_call
from rag.retriever import recuperar_hibrido

DB_PATH = Path(__file__).resolve().parents[2] / "database" / "jarvis.db"


@log_tool_call
def gerar_plano_estudo(tema: str = "", dias: int = 7) -> str:
    hoje = datetime.now()
    limite = hoje + timedelta(days=dias)

    conn = sqlite3.connect(str(DB_PATH))
    cursor = conn.cursor()
    cursor.execute(
        "SELECT titulo, data_hora, tipo FROM agenda "
        "WHERE data_hora BETWEEN ? AND ? ORDER BY data_hora ASC",
        (hoje.strftime("%Y-%m-%d %H:%M"), limite.strftime("%Y-%m-%d %H:%M"))
    )
    eventos = cursor.fetchall()

    cursor.execute("SELECT id, descricao FROM tarefas WHERE status = 'pendente'")
    tarefas_pendentes = cursor.fetchall()
    conn.close()

    if eventos:
        linhas_agenda = [f"  - [{ev[2].upper()}] {ev[1]}: {ev[0]}" for ev in eventos]
        bloco_agenda = "AGENDA (próximos {} dias):\n{}".format(dias, "\n".join(linhas_agenda))
    else:
        bloco_agenda = f"AGENDA: Nenhum evento nos próximos {dias} dias."

    if tarefas_pendentes:
        linhas_tarefas = [f"  - ID {t[0]}: {t[1]}" for t in tarefas_pendentes]
        bloco_tarefas = "TAREFAS PENDENTES:\n{}".format("\n".join(linhas_tarefas))
    else:
        bloco_tarefas = "TAREFAS PENDENTES: Nenhuma tarefa pendente."

    query_rag = tema if tema else "estudo revisão prova"
    bloco_material = "MATERIAL RELEVANTE:\n{}".format(recuperar_hibrido(pergunta=query_rag, k=3))

    contexto = "\n\n".join([bloco_agenda, bloco_tarefas, bloco_material])
    return (
        "INSTRUÇÃO DE SISTEMA: Com base no contexto abaixo, elabore um plano de estudo "
        "objetivo e priorizado. Destaque provas e prazos próximos, sugira uma sequência "
        "de estudo por dia e indique quais tarefas pendentes são mais urgentes. "
        "Use os trechos de material apenas como referência de conteúdo a cobrir.\n\n"
        + contexto
    )
