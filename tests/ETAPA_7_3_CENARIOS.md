# Etapa 7.3 — Cenários de integridade do banco

Execute todos os cenários somente no banco de testes. Não utilizar o banco de produção.

## 1. Preparação
- Atualizar a branch `feature/v3.0-multi-filial`.
- Confirmar que `DATA_DIR` aponta para `DragonServiceManager-Testes`.
- Preservar o backup de teste anterior à primeira inicialização com esta versão.

## 2. Verificação automatizada
Executar:
```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```
Resultado esperado: todos os testes de autorização e integridade passam.

## 3. Chaves estrangeiras
- Iniciar a aplicação e confirmar que não ocorre erro na inicialização.
- Abrir uma conexão SQLite nova e executar `PRAGMA foreign_keys;`.
- Resultado esperado: `1`.
- Executar `PRAGMA foreign_key_check;`.
- Resultado esperado: nenhuma linha retornada.

## 4. Proteção de registros históricos
- Abrir um pedido que possua recebimento e tentar excluir o pedido por qualquer fluxo administrativo disponível.
- Tentar excluir um recebimento, um estorno e uma quitação de comissão por acesso direto ao banco de teste.
- Tentar excluir um histórico de reabertura, comissão, atribuição de filial, transferência de responsabilidade e desconto.
- Resultado esperado: o SQLite rejeita as exclusões; nenhum registro histórico desaparece.
- Confirmar que cancelar um recebimento incorreto continua funcionando como operação de negócio, mantendo o lançamento com status cancelado e motivo.

## 5. Atribuição de filial
- Conferir pedidos com recebimentos registrados antes e depois de uma transferência de filial.
- Confirmar que cada recebimento permanece atribuído à filial em que foi registrado.
- Conferir estornos vinculados: a filial deve ser a mesma do pagamento original, mesmo após transferência do pedido.
- Conferir quitações de comissão: a filial deve corresponder à filial de origem histórica da venda.
- Resultado esperado: nenhuma movimentação histórica passa para a filial responsável atual apenas porque o pedido foi transferido.

## 6. Migração e consistência
- Na primeira inicialização, confirmar a criação de um backup `pre-data-integrity-*.db` na pasta `backups` do banco de testes.
- Confirmar que a versão `2026_12_20_data_integrity_v1` aparece em `schema_migration`.
- Reiniciar a aplicação uma segunda vez.
- Resultado esperado: a migração não duplica dados, não cria outro backup da mesma migração e a aplicação inicia normalmente.
- Confirmar que valores de pagamentos, estornos, comissões e totais dos pedidos permanecem iguais aos valores anteriores.

## 7. Critério de aprovação
A etapa só será considerada validada após:
- testes automatizados sem falhas;
- aplicação iniciando normalmente nas duas inicializações;
- ausência de violações em `PRAGMA foreign_key_check`;
- proteção das exclusões confirmada;
- atribuição histórica de filial conferida;
- valores financeiros e registros históricos preservados.
