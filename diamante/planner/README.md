# Planner

Módulo experimental. Use banco de homologação. API autenticada por token, permissões Django específicas para escrita. A geometria utiliza WGS84 e mantém o formato legado latitude/longitude. Plantios novos começam com área efetiva zero e área planejada explícita; subdivisões e edições marcam farmbox_update_geometry=False.

**Bloqueador antes do merge:** views legadas de sincronização Farmbox ainda não consultam farmbox_update_geometry, inclusive quando farmbox_update=False. Não foram alteradas por requisito de isolamento. Não sincronize registros editados no Planner antes de implementar e testar a proteção em todos os escritores Farmbox. Não execute migrações em produção até revisar. Plantios sem ID Farmbox devem ser validados em módulos legados. Divisão somente de talhões ainda não ocupados na safra/ciclo; alterações em plantios existentes não excluem registros. O formato legado não suporta polígonos com buracos/multipolígonos.

A API de divisão calcula novamente o corte ao confirmar; não confia nas coordenadas de resultados enviados pelo cliente.
