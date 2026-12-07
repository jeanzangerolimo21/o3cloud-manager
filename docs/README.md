# O3Cloud Manager v3.0

# Documentação Oficial

Versão: 1.1

Última atualização: Dezembro/2026

Status: Oficial

---

# Bem-vindo

Esta pasta contém toda a documentação oficial do O3Cloud Manager.

Toda pessoa ou Inteligência Artificial deverá iniciar por este documento.

O objetivo é garantir que todas as implementações sigam a arquitetura oficial do projeto.

---

# Ordem Obrigatória de Leitura

## 1.

AGENTS.md

Objetivo:

Compreender como atuar como membro da equipe de engenharia.

---

## 2.

PROJECT_CONTEXT.md

Objetivo:

Compreender o projeto, a empresa e os objetivos estratégicos.

---

## 3.

03-ARQUITETURA.md

Objetivo:

Compreender a arquitetura oficial do sistema.

---

## 4.

04-PADROES.md

Objetivo:

Aprender os padrões oficiais de desenvolvimento.

---

## 5.

05-SPRINT-ATUAL.md

Objetivo:

Identificar a Sprint atualmente em desenvolvimento.

Nunca implementar funcionalidades de outra Sprint sem autorização.

---

## 6.

08-ARCHITECTURE-FREEZE.md

Objetivo:

Identificar componentes protegidos.

Nunca alterar componentes homologados.

---

## 7.

15-CHECKLIST.md

Objetivo:

Validar toda implementação antes da homologação.

---

## 8.

16-DEFINITION-OF-DONE.md

Objetivo:

Verificar se a tarefa pode realmente ser considerada concluída.

---

# Documentação Complementar

## O3Cloud Central

- `81-O3CENTRAL-GUIA-OPERACIONAL-IMPLEMENTADO.md` — referência atual para
  arquitetura, operação, agentes, gateways, worker, permissões e diagnóstico.
- `72` a `80` — modelo, contrato original, decisões, homologação e runbooks;
  alguns são registros históricos e apontam para o guia atual.

Após compreender os documentos principais, consultar quando necessário:

06-BANCO-DE-DADOS.md

07-COMPONENTES.md

09-CHANGELOG.md

10-MODULOS.md

11-INTEGRACOES.md

12-FLUXOS-DE-NEGOCIO.md

13-DOMINIO.md

14-PROJETO-IA.md

ENGINEERING_PRINCIPLES.md

DOMAIN_RULES.md

AI_WORKFLOW.md

48-MELHORIAS-BETA-2026-08-21.md

51-PESQUISA-SATISFACAO-ROLAGEM-BETA.md

52-MELHORIAS-BETA-2026-08-26.md

---

# Estrutura Oficial

Toda implementação segue:

Repository

↓

Service

↓

Routes

↓

Templates

↓

Testes

↓

Homologação

↓

Documentação

↓

Git

Nunca alterar esta sequência.

---

# Antes de Escrever Código

Pergunte:

- Entendi completamente o problema?
- Estou na Sprint correta?
- Existe documentação relacionada?
- Existe código semelhante?
- Posso reutilizar?
- Estou alterando um componente homologado?
- Estou preservando a arquitetura?

Caso exista qualquer dúvida:

Pare.

Pergunte ao Product Owner.

Nunca assumir comportamento.

---

# Antes de Encerrar uma Tarefa

Executar obrigatoriamente:

✓ Checklist

✓ Definition of Done

✓ Revisão do Git Diff

✓ Atualização da documentação (quando aplicável)

✓ Homologação

Somente então iniciar a próxima tarefa.

---

# Objetivo Final

Toda Inteligência Artificial deverá utilizar esta documentação como fonte oficial de conhecimento.

O objetivo não é apenas produzir código.

O objetivo é produzir software de qualidade, consistente, previsível e alinhado com a visão estratégica da O3 Cloud.
