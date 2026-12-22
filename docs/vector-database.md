# Vector database and embeddings

## Embeddings

The embedding adapter uses `BAAI/bge-m3` through optional `FlagEmbedding`.
The model name, device, and batch size are configurable with
`EMBEDDING_MODEL`, `EMBEDDING_DEVICE`, and `EMBEDDING_BATCH_SIZE`. Embedding
inputs longer than the configured model token limit are divided into token
windows and combined with token-count weighting. Every result is checked for
the expected 1024 dimensions, finite values, and non-zero magnitude.

Model weights are not installed, downloaded, or loaded by ordinary tests.
Install the optional `embeddings` extra and run large generation workloads in
Colab; CPU execution can be selected for small, explicitly requested jobs.

## Qdrant

`QdrantVectorStore` supports Qdrant local mode for development and remote mode
through `QDRANT_URL` and `QDRANT_API_KEY`. Local mode uses `QDRANT_PATH`
(default `data/vector_store`); `QDRANT_COLLECTION` selects the collection.
The collection uses cosine similarity and validates vector dimensions.

Chunk IDs map to deterministic UUID point IDs. Upsert batches preserve the
complete chunk metadata payload. Search supports source ID and exact payload
filters; `inspect()` reports collection existence, point count, status, and
vector size. Repeated upserts replace points with the same stable ID.

Local mode persists its collection under `QDRANT_PATH`. Close the store with
`QdrantVectorStore.close()` before releasing the process or opening that same
path from another client. A newly constructed `QdrantVectorStore` can
initialize the existing collection and search the previously written points;
initializing with a different vector dimension fails rather than silently
changing the collection. Automated persistence tests use a temporary local
path, close the first client, and verify data through a separate client.

No hosted Qdrant service is required for tests. Tests use an isolated local
Qdrant instance and do not include vector databases or generated embeddings in
Git. Keep API keys in the environment or a secret manager, never in notebooks
or source files.
