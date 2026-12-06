from services.document_service import retrieve_document


def run_rag(config, query, user_id):
    file_id = config.get("fileId")
    if not file_id:
        return None
    return retrieve_document(file_id, user_id, query, config.get("topK", 3))
