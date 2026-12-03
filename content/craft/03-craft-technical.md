# The Craft — Projects and Technical Decisions

## Document Chat (Python / FastAPI)

A retrieval-augmented question answering system over uploaded documents.

### Chunking

Text is split on natural boundaries — paragraph breaks first, then line breaks,
then sentence endings — before being packed into overlapping chunks. This beats
a fixed character window because each chunk stays a coherent, self-contained
unit of meaning. A blind window cuts sentences mid-thought, so retrieval returns
fragments that no longer make sense on their own and the model has to guess at
the missing half.

### Retrieval and citations

Chunks are embedded and stored in a vector database with metadata. At query time
the top matches are numbered and passed to the model, which must return the
passage numbers it actually used. Citations are therefore derived from the
model's own report rather than invented after the fact.

### Storage

Local vector-store persistence keeps development friction low: no external
service is needed to run the project end to end.

## 2D Arcade Game (C++)

A small game built with C++ and OpenGL. Includes interface design, pause and
restart controls, and a core gameplay loop. The project demonstrates
object-oriented programming and graphics programming fundamentals — class
hierarchies for game entities on one side, and the render loop, coordinate
transforms, and buffer handling on the other.

## Skills

- Languages: Python, JavaScript, C++, SQL
- Backend: FastAPI, REST APIs
- AI: RAG pipelines, embeddings, vector databases
- Tools: Git and Docker
