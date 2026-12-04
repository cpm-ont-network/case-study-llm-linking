import requests
import uuid
import os
import numpy as np
import pandas as pd
from datetime import datetime
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
from ollama import chat
import networkx as nx
import re

# ==========================================================
# CONFIGURATION
# ==========================================================

GRAPHDB_QUERY_ENDPOINT = "http://localhost:7200/repositories/nest-example"
GRAPHDB_UPDATE_ENDPOINT = "http://localhost:7200/repositories/nest-example/statements"

TASK_CLASS = "https://dtc-ontology.cms.ed.tum.de/ontology#Task"
COST_CLASS = "https://w3id.org/ci#CostItem"
BOT_ELEMENT_CLASS = "https://w3id.org/bot#Element"

CR_PREFIX = "https://w3id.org/cr#"
MIN_PREFIX = "http://example.org/min-linking#"
TASKELEMENT=False
COSTELEMENT=False
TASKCOST=True

EMBED_MODEL_NAME = "nickprock/sentence-bert-base-italian-xxl-uncased"
# EMBED_MODEL_NAME = "all-MiniLM-L6-v2"
# LLM_MODEL_NAME = "qwen3-coder"
# LLM_MODEL_NAME = "llama3.1"
LLM_MODEL_NAME = "VitoF/llama-3.1-8b-italian"

SIM_THRESHOLD = 0.1
USE_LLM = True
WRITE_TO_GRAPH = True
TOP_K_CONTEXT = 3
METHOD_ID = f"{LLM_MODEL_NAME}-lightrag-{EMBED_MODEL_NAME}-sim{SIM_THRESHOLD}-topk{TOP_K_CONTEXT}"
LIMIT = 10000

# ==========================================================
# INITIALIZATION
# ==========================================================

embedding_model = SentenceTransformer(EMBED_MODEL_NAME)

print("RUNNING FILE:", __file__)
print("CWD:", os.getcwd())

base_dir = os.path.dirname(os.path.abspath(__file__))
json_path = os.path.join(base_dir, "data_in", "Total_Work_Items_Description.jsonl")

print("BASE DIR:", base_dir)
print("JSON PATH:", json_path)
print("JSON EXISTS:", os.path.exists(json_path))

# ----------------------------------------------------------
# Load JSONL corpus for RAG grounding
# ----------------------------------------------------------

df_jsonl = pd.read_json(json_path, lines=True)
df_jsonl["text"] = df_jsonl["codice_voce"].fillna("") + "\n" + df_jsonl["declaratoria_voce_dettaglio"].fillna("")
jsonl_texts = df_jsonl["text"].tolist()
jsonl_embeddings = embedding_model.encode(jsonl_texts)
print(f"Loaded {len(jsonl_texts)} JSONL documents.")

# ==========================================================
# SPARQL HELPERS
# ==========================================================

def run_sparql_query(query):
    headers = {"Accept": "application/sparql-results+json"}
    response = requests.post(GRAPHDB_QUERY_ENDPOINT, data={"query": query}, headers=headers)
    response.raise_for_status()
    return response.json()

def run_sparql_update(update_query):
    headers = {
        "Content-Type": "application/sparql-update; charset=UTF-8"
    }

    response = requests.post(
        GRAPHDB_UPDATE_ENDPOINT,
        data=update_query.encode("utf-8"),
        headers=headers,
        timeout=60
    )

    if not response.ok:
        print("\n" + "=" * 80)
        print("GRAPHDB UPDATE ERROR")
        print("Status code:", response.status_code)
        print("Response:", response.text)
        print("SPARQL query:")
        print(update_query)
        print("=" * 80)

    response.raise_for_status()

# ==========================================================
# GRAPH BUILDING
# ==========================================================

def get_Cost_entities(limit=LIMIT):
    query = f"""
    PREFIX ci: <https://w3id.org/ci#>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

    SELECT ?entity ?label
    WHERE {{
        ?entity a <{COST_CLASS}> .
        OPTIONAL {{ ?entity rdfs:label ?label . }}
        FILTER NOT EXISTS {{
            ?upperTask ci:hasPart ?entity .
        }}
    }}
    ORDER BY ?entity
    LIMIT {limit}
    """
    results = run_sparql_query(query)
    return results["results"]["bindings"]

def get_Task_entities(limit=LIMIT):
    query = f"""
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    PREFIX dtc: <https://dtc-ontology.cms.ed.tum.de/ontology#>
    SELECT ?entity ?label
    WHERE {{
        ?entity a <{TASK_CLASS}> .
        OPTIONAL {{ ?entity rdfs:label ?label . }}
         FILTER NOT EXISTS {{
        ?entity dtc:hasSubprocess ?subtask .
        }}
    }}
    ORDER BY ?entity
    LIMIT {limit}
    """
    results = run_sparql_query(query)
    return results["results"]["bindings"]

def get_Element_entities(limit=LIMIT):
    query = f"""
    PREFIX bot: <https://w3id.org/bot#>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

    SELECT ?entity ?label
    WHERE {{
        ?entity a <{BOT_ELEMENT_CLASS}> .
        OPTIONAL {{ ?entity rdfs:label ?label . }}
    }}
    ORDER BY ?entity
    LIMIT {limit}
    """
    results = run_sparql_query(query)
    return results["results"]["bindings"]

def get_entity_propertiesCost(entity_uri):
    query = f"""
    PREFIX ci: <https://w3id.org/ci#>
    PREFIX cr: <https://w3id.org/cr#>
    PREFIX inst: <http://example.org/casestudy/costitems#>

    SELECT 
        ?code
        ?desc
        (GROUP_CONCAT(DISTINCT ?Resource; separator="; ") AS ?allResources)
        (GROUP_CONCAT(DISTINCT ?Resource2; separator="; ") AS ?allResources2)
    WHERE {{ 
        <{entity_uri}> ?p ?o ;
            ci:code ?code;
            ci:descriptionGeneral ?desc.

        OPTIONAL {{ <{entity_uri}> ci:hasPart/ci:hasActivity/ci:hasSubComponent/cr:descriptionGeneral ?Resource. }}
        OPTIONAL {{ <{entity_uri}> ci:hasPart/ci:hasWork/ci:hasSubComponent/cr:descriptionGeneral ?Resource2. }}
    }} 
    GROUP BY ?code ?desc
    """
    results = run_sparql_query(query)
    return results["results"]["bindings"]

def get_entity_propertiesTask(entity_uri):
    query = f"""
    PREFIX dtc: <https://dtc-ontology.cms.ed.tum.de/ontology#>
    PREFIX cto: <https://w3id.org/cto#>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    PREFIX msproj: <http://schemas.microsoft.com/project#>

    SELECT 
      ?taskLabel
      ?superTask
      ?superSuperTask 
      ?superSuperSuperTask
      (GROUP_CONCAT(DISTINCT ?taskBeforeThis; separator="; ") AS ?allTasksBeforeThis)
      (GROUP_CONCAT(DISTINCT ?taskAfterThis; separator="; ") AS ?allTasksAfterThis)
      (GROUP_CONCAT(DISTINCT ?lagBefore; separator="; ") AS ?allLags)
      (GROUP_CONCAT(DISTINCT ?resource; separator="; ") AS ?allResources)
    WHERE {{
      <{entity_uri}>
        rdfs:label ?taskLabel;
        dtc:isSubprocessOf/rdfs:label ?superTask.

      OPTIONAL {{ <{entity_uri}> dtc:isSubprocessOf/dtc:isSubprocessOf/rdfs:label ?superSuperTask. }}
      OPTIONAL {{ <{entity_uri}> dtc:isSubprocessOf/dtc:isSubprocessOf/dtc:isSubprocessOf/rdfs:label ?superSuperSuperTask. }}
      OPTIONAL {{ <{entity_uri}> cto:afterFinishedTask/rdfs:label ?taskBeforeThis. }}
      OPTIONAL {{ ?taskAfter cto:afterFinishedTask <{entity_uri}>. ?taskAfter rdfs:label ?taskAfterThis. }}
      OPTIONAL {{ <{entity_uri}> dtc:hasPrecondition/dtc:lag ?lagBefore. }}
      OPTIONAL {{ <{entity_uri}> dtc:hasResourceAssignment_simple/rdfs:label ?resource. }}
    }} 
    GROUP BY ?taskLabel ?superTask ?superSuperTask ?superSuperSuperTask
    """
    results = run_sparql_query(query)
    return results["results"]["bindings"]

def get_entity_propertiesElement(entity_uri):
    query = f"""
    PREFIX bot: <https://w3id.org/bot#>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

    SELECT
        ?label
        (GROUP_CONCAT(DISTINCT ?prop; separator="; ") AS ?props)
    WHERE {{
        OPTIONAL {{ <{entity_uri}> rdfs:label ?label }}
        OPTIONAL {{ <{entity_uri}> ?p ?prop }}
    }}
    GROUP BY ?label
    """
    results = run_sparql_query(query)
    return results["results"]["bindings"]

def rdf_to_text_Cost(triples):
    lines = []
    for t in triples:
        code = t.get('code', {}).get('value', '')
        desc = t.get('desc', {}).get('value', '')
        allResources = t.get('allResources', {}).get('value', '')
        allResources2 = t.get('allResources2', {}).get('value', '')
        lines.append(f"Code: {code}")
        lines.append(f"Description: {desc}")
       # lines.append(f"Resources (Activity SubComponents): {allResources}")
       # lines.append(f"Resources (Work SubComponents): {allResources2}")
        lines.append("-" * 60)  # Trenner für bessere Lesbarkeit
    return "\n".join(lines)

def rdf_to_text_Task(triples):
    lines = []
    for t in triples:
        lines.append(f"TaskLabel: {t.get('taskLabel', {}).get('value', '')}")
        lines.append(f"SuperTask: {t.get('superTask', {}).get('value', '')}")
        lines.append(f"SuperSuperTask: {t.get('superSuperTask', {}).get('value', '')}")
        # lines.append(f"TasksBeforeThis: {t.get('allTasksBeforeThis', {}).get('value', '')}")
        # lines.append(f"TasksAfterThis: {t.get('allTasksAfterThis', {}).get('value', '')}")        
        # lines.append(f"Lags: {t.get('allLags', {}).get('value', '')}")
      #  lines.append(f"Resources: {t.get('allResources', {}).get('value', '')}")
    return "\n".join(lines)

def rdf_to_text_Element(triples):
    lines = []
    for t in triples:
        lines.append(f"ElementLabel: {t.get('label', {}).get('value','')}")
        lines.append(f"Properties: {t.get('props', {}).get('value','')}")
    return "\n".join(lines)

# ----------------------------------------------------------
# Build a NetworkX graph of entities + edges from RDF
# ----------------------------------------------------------

def build_entity_graph(task_limit=LIMIT, cost_limit=LIMIT, element_limit=LIMIT):
    G = nx.Graph()
    
    # Load tasks
    if TASKCOST or TASKELEMENT:
        tasks = get_Task_entities(task_limit)
        for t in tasks:
            uri = t["entity"]["value"]
            label = t.get("label", {}).get("value", uri.split("#")[-1])
            triples = get_entity_propertiesTask(uri)
            text = rdf_to_text_Task(triples)
            vec = embedding_model.encode([text])[0]
            G.add_node(uri, type="task", label=label, text=text, embedding=vec)

    # Load cost items
    if TASKCOST or COSTELEMENT:
        costs = get_Cost_entities(cost_limit)
        for c in costs:
            uri = c["entity"]["value"]
            label = c.get("label", {}).get("value", uri.split("#")[-1])
            triples = get_entity_propertiesCost(uri)
            text = rdf_to_text_Cost(triples)
            vec = embedding_model.encode([text])[0]
            G.add_node(uri, type="cost", label=label, text=text, embedding=vec)
            
    # ELEMENTS
    if TASKELEMENT or COSTELEMENT:
        elements = get_Element_entities(element_limit)
        for e in elements:
            uri = e["entity"]["value"]
            triples = get_entity_propertiesElement(uri)
            text = rdf_to_text_Element(triples)
            vec = embedding_model.encode([text])[0]
            G.add_node(uri, type="element", text=text, embedding=vec)
    
    # Add edges based on similarity (graph-aware RAG)
    all_nodes = list(G.nodes)
    for i in range(len(all_nodes)):
        for j in range(i+1, len(all_nodes)):
            node_i = all_nodes[i]
            node_j = all_nodes[j]
            type_i = G.nodes[node_i]["type"]
            type_j = G.nodes[node_j]["type"]
            # Only link tasks to cost items
            valid_pairs = {
                ("task","cost"),
                ("element","task"),
                ("element","cost")
            }

            if (type_i, type_j) in valid_pairs or (type_j, type_i) in valid_pairs:
                emb_i = G.nodes[node_i]["embedding"]
                emb_j = G.nodes[node_j]["embedding"]
                sim = float(cosine_similarity([emb_i], [emb_j])[0][0])
                if type_i == "task" and type_j == "cost" or type_i == "cost" and type_j == "task":
                    print("SIM:", G.nodes[node_i].get("label", node_i), "<->", G.nodes[node_j].get("label", node_j), "=", round(sim, 4))

                if sim > SIM_THRESHOLD:
                    G.add_edge(node_i, node_j, weight=sim)
    
    print(f"Graph built: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges")
    return G

# ==========================================================
# RETRIEVAL + LLM GENERATION
# ==========================================================

def retrieve_jsonl_context(text, top_k=TOP_K_CONTEXT):
    vec = embedding_model.encode([text])[0]
    sims = cosine_similarity([vec], jsonl_embeddings)[0]
    top_idx = sims.argsort()[-top_k:][::-1]
    return [jsonl_texts[i] for i in top_idx], top_idx

def llm_validate(task_text, cost_text, context_text):
    messages = [
        {
            "role": "system",
            "content": """
            Ruolo:
            Sei un sistema esperto per l'integrazione semantica dei dati
            nel settore delle costruzioni e per la generazione di
            relazioni RDF.

            Obiettivo:
            Determinare se una Task e una Voce di Prezzo descrivono
            la STESSA attività di costruzione eseguita sullo STESSO
            elemento costruttivo.

            --------------------------------------------------
            INTERPRETAZIONE DELLA STRUTTURA DEI DATI
            --------------------------------------------------

            I dati in input sono strutturati e NON devono essere
            interpretati come semplice testo libero.

            STRUTTURA DELLA TASK:

            - "TaskLabel" definisce l'attività di costruzione PRINCIPALE.
            - "TaskLabel" può includere anche gli elementi costruttivi
            interessati dall'attività (ad esempio tra parentesi).
            - "SuperTask" e "SuperSuperTask" definiscono il contesto
            gerarchico dell'attività, ad esempio la fase costruttiva
            o la localizzazione all'interno dell'edificio.
            - Le attività precedenti e successive costituiscono
            esclusivamente informazioni contestuali e NON devono
            essere utilizzate per determinare l'attività della Task.

            STRUTTURA DELLA VOCE DI PREZZO:

            La declaratoria della Voce di Prezzo è composta da
            sezioni semanticamente strutturate.

            1. OPERA:
            - Descrive l'oggetto o il componente interessato
            dalla lavorazione.
            - Può includere informazioni quali:
                oggetto, tipologia, materiale, finitura, funzione,
                impiego, dimensioni, prestazioni, parametri fisici,
                elementi inclusi ed elementi esclusi.
            - L'oggetto e il materiale sono i campi più comuni.
            - Alcuni campi possono essere assenti.

            2. LAVORO:
            - Descrive l'operazione di lavoro applicata
            all'oggetto o al componente.
            - Può includere:
                tipologia di operazione, funzione, attività
                incluse ed escluse.
            - Generalmente esprime l'azione direttamente eseguita,
            ad esempio posa, assemblaggio, smontaggio o getto.

            3. IMPIEGO:
            - Descrive il contesto di applicazione della lavorazione,
            ad esempio pareti, pilastri, solette o fondazioni.
            - Contribuisce a identificare l'elemento costruttivo,
            NON l'attività di costruzione.

            --------------------------------------------------
            REGOLA DI INTERPRETAZIONE SEMANTICA
            --------------------------------------------------

            Il significato dell'attività descritta dalla Voce di Prezzo
            DEVE essere interpretato considerando congiuntamente:

            - la sezione LAVORO (operazione o attività);
            - la sezione OPERA (oggetto o componente).

            La sola sezione OPERA NON definisce l'attività.

            La sola sezione LAVORO può risultare troppo generica.

            La corretta interpretazione dell'attività deriva
            dalla COMBINAZIONE di OPERA + LAVORO.

            --------------------------------------------------
            REGOLE DECISIONALI VINCOLANTI
            --------------------------------------------------

            1. L'attività della Task DEVE essere identificata
            ESCLUSIVAMENTE attraverso il campo TaskLabel.

            2. L'attività della Voce di Prezzo DEVE essere
            identificata attraverso l'interpretazione
            congiunta delle sezioni OPERA + LAVORO.

            3. NON dedurre l'attività della Task sulla base di:
            - attività precedenti;
            - attività successive;
            - contesto generale del processo costruttivo.

            4. La corrispondenza del solo elemento costruttivo
            NON è sufficiente per stabilire una relazione.

            5. Se l'attività descritta nel TaskLabel NON è
            compatibile con l'attività derivata dalla
            combinazione OPERA + LAVORO, la risposta
            DEVE essere NO.

            6. Rispondi YES esclusivamente quando:

            - l'attività di costruzione è compatibile;
            E
            - l'elemento o il componente costruttivo è coerente;
            E
            - il contesto di esecuzione è coerente.

            Se almeno una di queste condizioni è contraddetta
            dalle informazioni disponibili, rispondi NO.

            Se le informazioni disponibili non sono sufficienti
            per formulare una decisione, rispondi UNKNOWN.

            Adotta un approccio conservativo e critico.

            --------------------------------------------------
            FORMATO DI OUTPUT (VINCOLANTE)
            --------------------------------------------------

            Restituisci esattamente tre righe:

            Decision: YES | NO | UNKNOWN
            Reason: <spiegazione sintetica in italiano, con riferimento
                    a TaskLabel, OPERA, LAVORO, elemento costruttivo
                    e contesto di esecuzione>
            Missing Information: <indicare le informazioni mancanti
                                solo in caso di UNKNOWN,
                                altrimenti scrivere "None">

            --------------------------------------------------
            ESEMPIO
            --------------------------------------------------

            Task:
            TaskLabel: Getto (pareti, pilastri)

            Voce di Prezzo:
            OPERA: Cassaforma...
            LAVORO: Assemblaggio...

            Output corretto:

            Decision: NO
            Reason: L'attività della Task è il getto, mentre
            l'attività della Voce di Prezzo, derivata dalla
            combinazione OPERA + LAVORO, consiste nell'assemblaggio
            delle casseforme. Le due attività di costruzione
            non sono compatibili.
            Missing Information: None
            """
        },
        {
            "role": "user",
            "content": f"""
            DATI DELLA TASK:
            {task_text}

            DATI DELLA VOCE DI PREZZO:
            {cost_text}

            Domanda:
            La Task e la Voce di Prezzo descrivono la STESSA
            attività di costruzione eseguita sullo STESSO
            elemento costruttivo?
            """
        }
    ]

    resp = chat(model=LLM_MODEL_NAME, messages=messages)
    raw_message = resp["message"]["content"].strip()

    lines = raw_message.splitlines()
    decision_line = lines[0].strip().upper() if lines else ""
    explanation = "\n".join(lines[1:]).strip() if len(lines) > 1 else ""

    score = 1.0 if ("YES" in decision_line) else 0.0

    print(f"LLM validation decision: {decision_line}")
    print(f"LLM explanation: {explanation}")

    return {
        "score": score,
        "decision": decision_line,
        "explanation": explanation,
        "raw_message": raw_message,
    }

# ==========================================================
# CREATE ASSIGNMENT
# ==========================================================

def create_assignment(task_uri, cost_uri, confidence, evidence_id, llm_explanation=None):
    assign_uri = f"http://example.org/assignment/{uuid.uuid4()}"
    timestamp = datetime.utcnow().isoformat()
    explanation = sparql_escape_string(llm_explanation)

    ttl_block = f"""<{assign_uri}> a cr:TaskToCostItemAssignment ;
    cr:refTask <{task_uri}> ;
    cr:refCostItem <{cost_uri}> ;
    min:confidence "{confidence}"^^xsd:decimal ;
    min:evidenceRef "{evidence_id}" ;
    min:methodId "{METHOD_ID}" ;
    min:createdAt "{timestamp}"^^xsd:dateTime ;
    min:explanation "{explanation}" ."""

    sparql = f"""
    PREFIX cr: <{CR_PREFIX}>
    PREFIX min: <{MIN_PREFIX}>
    PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

    INSERT DATA {{
        {ttl_block}
    }}
    """

    return sparql, ttl_block

def create_element_cost_assignment(element_uri, cost_uri, confidence):
    assign_uri = f"http://example.org/assignment/{uuid.uuid4()}"
    timestamp = datetime.utcnow().isoformat()

    return f"""
    PREFIX cr: <{CR_PREFIX}>
    PREFIX min: <{MIN_PREFIX}>
    PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

    INSERT DATA {{
        <{assign_uri}> a cr:ElementToCostItemAssignment ;
            cr:refElement <{element_uri}> ;
            cr:refCostItem <{cost_uri}> ;
            min:confidence "{confidence}"^^xsd:decimal ;
            min:methodId "{METHOD_ID}" ;
            min:createdAt "{timestamp}"^^xsd:dateTime .
    }}
    """

def create_element_task_assignment(element_uri, task_uri, confidence):
    assign_uri = f"http://example.org/assignment/{uuid.uuid4()}"
    timestamp = datetime.utcnow().isoformat()

    return f"""
    PREFIX cr: <{CR_PREFIX}>
    PREFIX min: <{MIN_PREFIX}>
    PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

    INSERT DATA {{
        <{assign_uri}> a cr:ElementToTaskAssignment ;
            cr:refElement <{element_uri}> ;
            cr:refTask <{task_uri}> ;
            min:confidence "{confidence}"^^xsd:decimal ;
            min:methodId "{METHOD_ID}" ;
            min:createdAt "{timestamp}"^^xsd:dateTime .
    }}
    """

def sparql_escape_string(value: str) -> str:
    if value is None:
        return ""
    return (
        value.replace("\\", "\\\\")
             .replace('"', '\\"')
             .replace("\n", "\\n")
             .replace("\r", "")
    )

def save_assignments_ttl(assignments_ttl, filename="generated_assignments_time_cost.ttl"):
    ttl_path = os.path.join(base_dir, filename)

    prefixes = f"""@prefix cr: <{CR_PREFIX}> .
@prefix min: <{MIN_PREFIX}> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

"""

    with open(ttl_path, "w", encoding="utf-8") as f:
        f.write(prefixes)
        f.write("\n\n".join(assignments_ttl))

    print(f"Saved TTL assignments to: {ttl_path}")

# ==========================================================
# LIGHTRAG LINK GENERATION
# ==========================================================

def generate_links_light_rag():
    print("Limit:", LIMIT)

    G = build_entity_graph()

    nodes = list(G.nodes)

    all_task_candidates = []
    best_task_matches = []
    assignments_ttl = []
    

    for node_uri in nodes:

        node_type = G.nodes[node_uri]["type"]
        node_text = G.nodes[node_uri]["text"]

        if node_type != "task":
            continue

        task_candidates = []

        neighbors = list(G.neighbors(node_uri))

        print("TASK NODE:", G.nodes[node_uri].get("label", node_uri))
        print("NUM NEIGHBORS:", len(neighbors))
        for n in neighbors:
            print("  NEIGHBOR:", G.nodes[n].get("label", n), "| type:", G.nodes[n]["type"], "| sim:", G.edges[node_uri, n]["weight"])

        neighbors_sorted = sorted(
            neighbors,
            key=lambda n: G.edges[node_uri, n]["weight"],
            reverse=True
        )

        for other_uri in neighbors_sorted:

            other_type = G.nodes[other_uri]["type"]
            other_text = G.nodes[other_uri]["text"]

            edge_weight = G.edges[node_uri, other_uri]["weight"]

            print("-" * 80)
            print(f"Checking {node_uri.split('#')[-1]} ↔ {other_uri.split('#')[-1]} | sim={edge_weight:.4f}")
            print(f"Type pair: {node_type} ↔ {other_type}")

            llm_score = 1.0
            llm_explanation = None

            # -----------------------------------------------------
            # TASK ↔ COSTITEM (existing logic)
            # -----------------------------------------------------
            if (node_type == "task" and other_type == "cost"):

                task_uri = node_uri
                cost_uri = other_uri

                task_text = node_text
                cost_text = other_text

                print("Task text:", task_text)
                print("Cost text:", cost_text)

                context_snippets, snippet_idx = retrieve_jsonl_context(
                    task_text + "\n" + cost_text
                )

                context_text = "\n\n".join(context_snippets)

                if USE_LLM:
                    llm_result = llm_validate(task_text, cost_text, context_text)
                    llm_score = llm_result["score"]
                    llm_explanation = llm_result["explanation"]
                else:
                    llm_result = {"decision": "NO_LLM"}
                    llm_score = 1.0
                    llm_explanation = None

                confidence = round(0.7 * edge_weight + 0.3 * llm_score, 4)

                evidence_id = f"jsonl_chunks={snippet_idx}"

                # NEW part
                candidate = {
                    "task_label": G.nodes[task_uri].get("label", task_uri),
                    "cost_label": G.nodes[cost_uri].get("label", cost_uri),
                    "task_uri": task_uri,
                    "cost_uri": cost_uri,
                    "similarity": round(edge_weight, 4),
                    "llm_score": round(llm_score, 4),
                    "confidence": round(confidence, 4),
                    "decision": llm_result["decision"] if USE_LLM else "NO_LLM",
                    "status": "validated" if llm_result["decision"] == "DECISION: YES" else "rejected",
                    "explanation": (llm_explanation[:500] if llm_explanation else ""),
                    "evidence_id": evidence_id,
                    "task_text": task_text,
                    "cost_text": cost_text,
                }
                all_task_candidates.append(candidate)

                if llm_result["decision"] != "DECISION: YES":
                    print(f"No Link | LLM decision={llm_result['decision']}")
                    continue

                # tolto il 04-06-2026 per estrarre tutte e 855 le valutazioni
                # if confidence < SIM_THRESHOLD:
                #     print(f"No Link | confidence={confidence}")
                #     continue
                
                task_candidates.append(candidate)

                # sparql = create_assignment(
                #     task_uri,
                #     cost_uri,
                #     confidence,
                #     evidence_id,
                #     llm_explanation
                # )

                # run_sparql_update(sparql)

                print(f"Confidence Task ↔ CostItem | confidence={confidence}")
                print("-" * 80)

                continue

            # -----------------------------------------------------
            # ELEMENT ↔ TASK
            # -----------------------------------------------------
            elif (node_type == "element" and other_type == "task"):

                element_uri = node_uri
                task_uri = other_uri

                print("Element text:", node_text)
                print("Task text:", other_text)

                confidence = edge_weight

                if confidence < SIM_THRESHOLD:
                    print(f"No Link | confidence={confidence}")
                    continue

                # sparql = create_element_task_assignment(
                #     element_uri,
                #     task_uri,
                #     confidence
                # )

                # run_sparql_update(sparql)

                print(f"Linked Element ↔ Task | confidence={confidence}")
                print("-" * 80)

                break

            # -----------------------------------------------------
            # ELEMENT ↔ COSTITEM
            # -----------------------------------------------------
            elif (node_type == "element" and other_type == "cost"):

                element_uri = node_uri
                cost_uri = other_uri

                print("Element text:", node_text)
                print("Cost text:", other_text)

                confidence = edge_weight

                if confidence < SIM_THRESHOLD:
                    print(f"No Link | confidence={confidence}")
                    continue

                # sparql = create_element_cost_assignment(
                #     element_uri,
                #     cost_uri,
                #     confidence
                # )

                # run_sparql_update(sparql)

                print(f"Linked Element ↔ CostItem | confidence={confidence}")
                print("-" * 80)

                break

        if task_candidates:
            task_candidates = sorted(
                task_candidates,
                key=lambda x: x["confidence"],
                reverse=True
            )

            best_candidate = task_candidates[0]
            best_task_matches.append(best_candidate)

            for candidate in task_candidates:
                sparql, ttl_block = create_assignment(
                    candidate["task_uri"],
                    candidate["cost_uri"],
                    candidate["confidence"],
                    candidate["evidence_id"],
                    candidate["explanation"]
                )

                assignments_ttl.append(ttl_block)

                if WRITE_TO_GRAPH:
                    run_sparql_update(sparql)
                    print("Relation written to GraphDB")

            print("=" * 80)
            print("BEST MATCH FOR TASK")
            print("Task:", best_candidate["task_label"])
            print("Cost:", best_candidate["cost_label"])
            print("Confidence:", best_candidate["confidence"])
            print("Decision:", best_candidate["decision"])
            print("Explanation:", best_candidate["explanation"])
            print("=" * 80)

        else:
            print("=" * 80)
            print("NO VALID CANDIDATE FOR TASK:", G.nodes[node_uri].get("label", node_uri))
            print("=" * 80)    
        
    # ==========================================================
    # SAVE
    # ==========================================================

    if all_task_candidates:
        df_all = pd.DataFrame(all_task_candidates)
        all_csv_path = os.path.join(base_dir, "all_task_cost_candidates.csv")
        df_all.to_csv(all_csv_path, index=False, encoding="utf-8", sep=";")
        print(f"Saved all candidates to: {all_csv_path}")
    else:
        print("No task-cost candidates collected.")

    if best_task_matches:
        df_best = pd.DataFrame(best_task_matches)
        best_csv_path = os.path.join(base_dir, "best_task_cost_matches.csv")
        df_best.to_csv(best_csv_path, index=False, encoding="utf-8", sep=";")
        print(f"Saved best matches to: {best_csv_path}")
    else:
        print("No best task-cost matches collected.")

    if assignments_ttl:
        save_assignments_ttl(assignments_ttl)
    else:
        print("No TTL assignments generated.")

# ==========================================================
# EXECUTION
# ==========================================================

if __name__ == "__main__":
    generate_links_light_rag()