# Assistant evaluation

`documents/` holds a made-up college's rules. `questions.txt` holds the questions, what must be found and what the answer must contain. Odd questions of each kind are for tuning; even ones are held out and only used for the final figures.

Run it in its own database and vector collection:

```
docker compose exec mysql sh -c 'MYSQL_PWD=$MYSQL_PASSWORD mysql -u$MYSQL_USER -e "CREATE DATABASE IF NOT EXISTS test_helpdesk_eval CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"'
docker compose run --rm --no-deps -e WARM_UP= -e MYSQL_DATABASE=test_helpdesk_eval -e CHROMA_PREFIX=eval -v ./evaluation/results:/tmp ai python manage.py evaluate_assistant --split held-out
```

On a laptop this takes about 15 minutes. `--split tuning`, `--retrieval-only` and `--kind hinglish` run parts of it. After changing a document in `documents/`, start with an empty database.
