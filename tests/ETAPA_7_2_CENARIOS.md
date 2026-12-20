# Etapa 7.2 — Cenários de validação de permissões e segurança

Executar somente no banco de testes, nunca no banco de produção.

## Matriz de contas

- Administrador: acesso global às filiais e funções administrativas.
- Gerente: acesso apenas às filiais principal e adicionais vinculadas.
- Vendedor: acesso aos pedidos próprios/atribuídos e às filiais vinculadas.
- Cargo personalizado: acesso conforme permissões explícitas e vínculos de filial.

## Cenários de filial e permissões

1. Com gerente vinculado somente à filial A, abrir a listagem de filiais e confirmar que a filial B não aparece.
2. Tentar enviar POST direto para renomear e ativar/desativar a filial B; a resposta deve ser HTTP 403 e os dados devem permanecer inalterados.
3. Tentar alterar preço/disponibilidade de serviço na filial B por POST direto; a resposta deve ser HTTP 403.
4. Inicializar o banco de testes com a migração de permissões já aplicada e confirmar que a permissão padrão branches.view_all foi removida do cargo Gerência.
5. Conceder uma exceção individual branches.view_all a um gerente e confirmar que ela não amplia seu escopo de filiais.
6. Confirmar que o Administrador continua acessando e administrando todas as filiais.

## Pedidos e módulo operacional

7. Tentar abrir diretamente /operacional/pedidos/<id> para pedido de filial fora do escopo; deve retornar HTTP 403.
8. Repetir a tentativa usando os endpoints de agenda, tarefas e liberação; nenhuma alteração deve ser gravada.
9. Tentar solicitar responsabilidade de um pedido fora do próprio escopo; deve retornar HTTP 403.
10. Transferir um pedido para colaborador sem acesso à filial responsável; a transferência deve ser recusada.
11. Criar solicitação de responsabilidade válida, retirar o acesso do solicitante à filial e tentar aprová-la; a aprovação deve ser recusada e o responsável atual preservado.

## Exportações e acesso direto

12. Tentar acessar diretamente as URLs de exportação com vendedor; deve retornar HTTP 403.
13. Tentar exportar dados de filial fora do escopo como gerente; não deve retornar registros dessa filial.
14. Confirmar que notificações e ações de leitura/limpeza continuam limitadas ao próprio usuário.
15. Confirmar que cargos sem a permissão exigida recebem HTTP 403 mesmo acessando a URL diretamente.
16. Abrir diretamente o detalhe de um cliente com histórico apenas em outra filial e confirmar que o último pedido/vendedor exibido respeita o escopo autorizado.

## Critério de aprovação

Todos os testes negativos devem resultar em HTTP 403 (ou resposta sem dados quando esse for o contrato do endpoint), sem alterações no banco. Os testes positivos do Administrador e dos usuários vinculados devem continuar funcionando. Registrar resultados e eventuais falhas antes de avançar para a etapa 7.3.
