import re
from pathlib import Path

from utils.interceptor import log_tool_call

LOG_PATH = Path(__file__).resolve().parents[2] / "logs" / "tool_calls.log"

ERROS_CONHECIDOS = [
    {
        "tipo": "generation",
        "ferramenta": "agente (api.py)",
        "mensagem_bruta": "formato JSON inválido na chamada de ferramenta",
        "causa": "O LLM gerou uma resposta com JSON malformado ao tentar chamar uma ferramenta.",
        "solucao": "Reforçar no SYSTEM_PROMPT que a resposta deve conter APENAS o JSON da ferramenta, sem texto adicional antes ou depois.",
    },
    {
        "tipo": "generation",
        "ferramenta": "agente (api.py)",
        "mensagem_bruta": "ferramenta não encontrada no dicionário available_functions",
        "causa": "O LLM alucionou um nome de ferramenta que não existe em available_functions.",
        "solucao": "Listar todos os nomes de ferramentas explicitamente no SYSTEM_PROMPT e instruir o modelo a usar apenas esses nomes exatos.",
    },
    {
        "tipo": "tool_call",
        "ferramenta": "agente (api.py)",
        "mensagem_bruta": "MAX_TOOL_ITERATIONS excedido (limite de 5 iterações)",
        "causa": "O agente entrou em um ciclo de chamadas de ferramentas sem produzir resposta final, atingindo o limite de 5 iterações.",
        "solucao": "Revisar se o resultado da ferramenta está sendo inserido corretamente no histórico. Verificar se o prompt de retorno está claro o suficiente para encerrar o loop.",
    },
    {
        "tipo": "validation",
        "ferramenta": "adicionar_evento_agenda / editar_evento_agenda",
        "mensagem_bruta": "Erro: Formato de data_hora inválido. O LLM deve usar 'YYYY-MM-DD HH:MM'.",
        "causa": "O LLM forneceu uma string de data que não corresponde ao formato obrigatório 'YYYY-MM-DD HH:MM'.",
        "solucao": "Garantir que o SYSTEM_PROMPT especifique o formato de data de forma proeminente. Considerar validação prévia no agente antes de passar o argumento para a ferramenta.",
    },
    {
        "tipo": "retrieval",
        "ferramenta": "remover_tarefa / editar_tarefa / remover_evento_agenda / editar_evento_agenda",
        "mensagem_bruta": "Nenhuma tarefa/evento encontrada com o ID fornecido",
        "causa": "O LLM forneceu um ID inexistente no banco de dados, possivelmente inventado ou desatualizado no contexto da conversa.",
        "solucao": "Chamar listar_tarefas ou consultar_agenda antes de remover/editar para obter os IDs reais do banco.",
    },
    {
        "tipo": "system",
        "ferramenta": "iniciar_quiz / buscar_material_rag / gerar_plano_estudo",
        "mensagem_bruta": "Banco de dados de texto não encontrado. Execute o ingest.py primeiro.",
        "causa": "O arquivo chunks.json ou os índices FAISS/BM25 não foram gerados porque o script ingest.py não foi executado.",
        "solucao": "Executar 'python src/rag/ingest.py' para gerar os arquivos de índice. Verificar se faiss_index.bin, bm25_index.pkl e chunks.json existem em database/.",
    },
    {
        "tipo": "ambiguity",
        "ferramenta": "editar_tarefa / editar_evento_agenda",
        "mensagem_bruta": "Nenhuma alteração fornecida. Informe uma nova descrição ou status.",
        "causa": "O LLM chamou uma ferramenta de edição sem fornecer nenhum campo novo, provavelmente porque não identificou o que o usuário queria alterar.",
        "solucao": "Antes de chamar editar_tarefa ou editar_evento_agenda, confirmar com o usuário qual campo deseja alterar (descrição, status, título, data, etc.).",
    },
]

_LINE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"
    r" \| Tool Name: (\S+)"
    r" \| Input Parameters: .+?"
    r" \| (?:Output: (Erro:.+)|ERROR: (.+))$"
)


def _parse_log_errors() -> list:
    if not LOG_PATH.exists():
        return []
    errors = []
    with open(LOG_PATH, "r", encoding="utf-8") as f:
        for line in f:
            m = _LINE_RE.match(line.strip())
            if not m:
                continue
            soft_err = m.group(2)
            hard_err = m.group(3)
            if soft_err or hard_err:
                errors.append({
                    "tool": m.group(1),
                    "message": soft_err or hard_err,
                    "source": "soft" if soft_err else "hard",
                })
    return errors


def _classificar(tool: str, message: str) -> str:
    msg = message.lower()
    if any(k in msg for k in ["banco de dados", "chunks.json", "faiss", "índice", "ingest"]):
        return "system"
    if any(k in msg for k in ["nenhuma tarefa encontrada", "nenhum evento encontrado"]):
        return "retrieval"
    if any(k in msg for k in ["formato", "inválido", "data_hora", "yyyy-mm-dd", "nenhuma alteração"]):
        return "validation"
    if any(k in msg for k in ["json", "ferramenta", "json inválido"]):
        return "generation"
    if any(k in msg for k in ["iteraç", "limite"]):
        return "tool_call"
    if any(k in msg for k in ["informe", "ao menos"]):
        return "ambiguity"
    return "generation"


def _lookup_catalog(tipo: str, tool: str) -> dict:
    for entry in ERROS_CONHECIDOS:
        if entry["tipo"] == tipo:
            return entry
    return ERROS_CONHECIDOS[0]


@log_tool_call
def analisar_erros() -> str:
    """Analisa o log de chamadas de ferramentas e retorna um relatório de erros classificados."""
    erros_log = _parse_log_errors()

    erros_unificados = []
    for e in erros_log:
        tipo = _classificar(e["tool"], e["message"])
        ref = _lookup_catalog(tipo, e["tool"])
        erros_unificados.append({
            "tipo": tipo,
            "ferramenta": e["tool"],
            "mensagem_bruta": e["message"],
            "causa": ref["causa"],
            "solucao": ref["solucao"],
            "_origem": "log",
        })

    catalog_added = []
    seen_pairs = {(x["tipo"], x["ferramenta"]) for x in erros_unificados}
    for item in ERROS_CONHECIDOS:
        if len(erros_unificados) + len(catalog_added) >= 3:
            break
        pair = (item["tipo"], item["ferramenta"])
        if pair not in seen_pairs:
            catalog_added.append({**item, "_origem": "catálogo"})
            seen_pairs.add(pair)

    todos = erros_unificados + catalog_added

    if len(todos) < 3:
        for item in ERROS_CONHECIDOS:
            if len(todos) >= 3:
                break
            pair = (item["tipo"], item["ferramenta"])
            if pair not in {(x["tipo"], x["ferramenta"]) for x in todos}:
                todos.append({**item, "_origem": "catálogo"})

    n_log = len(erros_unificados)
    n_cat = len(todos) - n_log

    linhas = [
        "=== RELATÓRIO DE ANÁLISE DE ERROS DO JARVIS ===",
        f"Total de erros analisados: {len(todos)} ({n_log} do log, {n_cat} do catálogo de sistema)",
        "",
    ]
    for i, erro in enumerate(todos, start=1):
        origem = erro.get("_origem", "catálogo")
        linhas += [
            f"--- Erro {i} [{origem}] ---",
            f"Tipo:       {erro['tipo']}",
            f"Ferramenta: {erro['ferramenta']}",
            f"Mensagem:   {erro['mensagem_bruta']}",
            f"Causa:      {erro['causa']}",
            f"Solução:    {erro['solucao']}",
            "",
        ]
    linhas.append("=== FIM DO RELATÓRIO ===")
    return "\n".join(linhas)
