# Cadastro incremental de propriedades

API sob `/diamante/farm-setup/`, autenticada exclusivamente pelo Firebase Bearer token (app existente balanca-ubs). Somente custom claim `admin: true` ativa e não exclusiva FarmAplicações.

- `GET catalog/` e `GET projects/<id>/plots/`: estrutura e indicadores de talhões base ativos.
- `POST import-kml/`: multipart com campos `files`, um ou vários KMLs. Retorna candidatos, área geodésica e erros sem escrever no banco.
- `POST preview/`: JSON `{"rows":[{"farm":"Fazenda A","farm_code":"10","project":"Projeto A","project_code":"101","plot":"F01","area":"23.45","points":[...]}]}`. Códigos opcionais; podem ser sugeridos, observadas unicidade e dimensão do ID de talhão. O frontend permite importar e mapear colunas XLS/XLSX antes desta etapa. Para cadastrar apenas estrutura, omita talhão/área/geometria.
- `POST confirm/`: JSON `{"data": <mesmo payload>, "token": <token da prévia>}`. Prévia assinada, vinculada ao UID e aos dados/resultados e válida por 30 minutos. Revalida sob transação e bloqueios. Uma falha cancela todo o lote.
- `PATCH config/<farm|project|plot>/<id>/`: atualização explícita de campos permitidos, com versão otimista e auditoria. Identificadores e relacionamentos principais protegidos.
- `GET history/`: últimas 100 operações, com autor e resultados.

Fazendas/projetos/talhões ativos existentes são identificados pelo nome sem distinção de caixa. Nomes de projetos são globalmente únicos. Novos talhões raiz são marcados no mapa base, mesmo quando ainda não têm geometria. Novos projetos começam sem integrações externas habilitadas; nenhum ID externo é inventado.

O KML só complementa contornos ausentes. Não altera áreas oficiais existentes, não sobrescreve contornos nem desmarca talhões ausentes de uma importação incremental. Plantios elegíveis recebem somente geometria e centro usando o serviço do Planner; áreas planejadas, plantadas e colhidas permanecem intactas. Furos, sobreposições superiores à tolerância do Planner e contornos inválidos são bloqueados. Contornos anteriores inválidos geram aviso porque não é possível comparar sua sobreposição.

Migração: `python manage.py migrate` (0163_farm_setup_event). Não altera dados históricos. Deve ser implantada antes do frontend. Nenhuma nova variável de ambiente se a autenticação FarmAplicações já estiver configurada.
