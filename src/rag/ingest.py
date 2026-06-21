# src/rag/ingest.py
import json
import pickle
import os
import faiss
from pathlib import Path
from dotenv import load_dotenv
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.pipeline.standard_pdf_pipeline import StandardPdfPipeline
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer
import regex as re

load_dotenv()


def tokenizar(texto):
    return re.findall(r"\w+", texto.lower())


# ─── Detecção de tipo de documento ────────────────────────────────────────────

# Dois sinais são usados:
#
#  1. RAZÃO DE HEADINGS (ratio_headings)
#     Headings Markdown (linhas que começam com #, ## ou ###) correspondem
#     a títulos de slides ou seções. Em slides convertidos, praticamente
#     cada slide vira um heading; em papers, headings são raros em relação
#     ao volume total de texto.
#     → Limiar: > 5% das linhas são headings  ⟹  "slides"
#     Esse valor foi escolhido empiricamente: slides típicos têm 1 heading
#     a cada 5–10 linhas de conteúdo, enquanto papers ficam abaixo de 1%.
#
#  2. COMPRIMENTO MÉDIO DE PARÁGRAFO (avg_para_len)
#     Parágrafos são delimitados por linhas em branco ("\n\n"). Papers e
#     apostilas tendem a ter parágrafos longos e densos (> 400 caracteres).
#     Documentos mais fragmentados — FAQs, listas, resumos — ficam abaixo.
#     → Limiar: média > 400 chars por parágrafo  ⟹  "paper"
#
#  Fallback: qualquer documento que não se encaixe nos dois casos acima
#  é classificado como "geral" e recebe chunking por janela deslizante.
# ──────────────────────────────────────────────────────────────────────────────
def detectar_tipo_documento(markdown: str) -> str:
    linhas = markdown.split("\n")
    n_headings = sum(1 for l in linhas if re.match(r"^#{1,3}\s", l))
    ratio_headings = n_headings / max(len(linhas), 1)

    if ratio_headings > 0.05:
        return "slides"

    paragrafos = [p for p in markdown.split("\n\n") if p.strip()]
    avg_para_len = sum(len(p) for p in paragrafos) / max(len(paragrafos), 1)

    if avg_para_len > 400:
        return "paper"

    return "geral"


def chunkar_slides(markdown: str) -> list:
    # Lookahead split: cada heading inicia um novo chunk que inclui seu conteúdo.
    secoes = re.split(r"(?m)(?=^#{1,3}\s)", markdown)
    return [s.strip() for s in secoes if len(s.strip()) >= 50]


def chunkar_paper(markdown: str) -> list:
    # Parágrafo atual + primeira frase do próximo como sobreposição,
    # evitando que conceitos que transbordam entre parágrafos sejam perdidos.
    paragrafos = [p.strip() for p in markdown.split("\n\n") if p.strip()]
    chunks = []
    for i, para in enumerate(paragrafos):
        if len(para) < 100:
            continue
        if i + 1 < len(paragrafos):
            match = re.match(r"([^.!?]+[.!?])", paragrafos[i + 1])
            overlap = match.group(1).strip() if match else ""
            chunk = f"{para} {overlap}".strip() if overlap else para
        else:
            chunk = para
        chunks.append(chunk)
    return chunks


def chunkar_geral(markdown: str, tamanho: int = 300, sobreposicao: int = 50) -> list:
    # Janela deslizante sobre palavras: garante cobertura uniforme independente
    # da estrutura do documento, com sobreposição para preservar contexto.
    palavras = markdown.split()
    chunks = []
    inicio = 0
    while inicio < len(palavras):
        fim = min(inicio + tamanho, len(palavras))
        chunk = " ".join(palavras[inicio:fim])
        if len(chunk) >= 100:
            chunks.append(chunk)
        inicio += tamanho - sobreposicao
    return chunks


def ingest_all_documents(data_dir: str = "./data", output_dir: str = "./database"):
    data_path = Path(data_dir)
    pdf_files = list(data_path.glob("*.pdf"))

    if len(pdf_files) == 0:
        print(f"Nenhum arquivo PDF encontrado na pasta: {data_dir}")
        return

    pipeline_options = PdfPipelineOptions()
    pipeline_options.do_ocr = False
    pipeline_options.do_table_structure = True

    converter = DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(
                pipeline_cls=StandardPdfPipeline,
                pipeline_options=pipeline_options,
            )
        }
    )
    all_chunks = []
    global_chunk_index = 0

    print(f"Iniciando varredura de {len(pdf_files)} arquivos...")

    for i in range(len(pdf_files)):
        pdf_path = pdf_files[i]
        print(f"[{i}] Processando: {pdf_path.name}")

        resultado = converter.convert(str(pdf_path))
        texto_markdown = resultado.document.export_to_markdown()

        tipo = detectar_tipo_documento(texto_markdown)
        if tipo == "slides":
            chunks_filtrados = chunkar_slides(texto_markdown)
        elif tipo == "paper":
            chunks_filtrados = chunkar_paper(texto_markdown)
        else:
            chunks_filtrados = chunkar_geral(texto_markdown)

        print(f"  Tipo detectado: {tipo} → {len(chunks_filtrados)} chunks")

        for j in range(len(chunks_filtrados)):
            all_chunks.append({
                "id": f"chunk_{global_chunk_index:04d}",
                "texto": chunks_filtrados[j],
                "fonte": pdf_path.name
            })
            global_chunk_index += 1

    print(f"\nTotal de {len(all_chunks)} chunks extraídos. Gerando índices...")

    corpus_tokenizado = [tokenizar(c["texto"]) for c in all_chunks]
    indice_bm25 = BM25Okapi(corpus_tokenizado)

    print("Calculando embeddings semânticos (isso pode levar alguns minutos)...")
    modelo_embed = SentenceTransformer("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
    textos = [c["texto"] for c in all_chunks]
    matriz_emb = modelo_embed.encode(textos, normalize_embeddings=True).astype("float32")

    dim = matriz_emb.shape[1]
    indice_faiss = faiss.IndexFlatIP(dim)
    indice_faiss.add(matriz_emb)

    Path(output_dir).mkdir(parents=True, exist_ok=True)

    with open(f"{output_dir}/chunks.json", "w", encoding="utf-8") as f:
        json.dump(all_chunks, f, ensure_ascii=False)

    with open(f"{output_dir}/bm25_index.pkl", "wb") as f:
        pickle.dump(indice_bm25, f)

    faiss.write_index(indice_faiss, f"{output_dir}/faiss_index.bin")

    with open(f"{output_dir}/embeddings_matrix.pkl", "wb") as f:
        pickle.dump(matriz_emb, f)

    print("\nIngestão concluída e índices salvos no disco com sucesso.")


if __name__ == "__main__":
    ingest_all_documents()
