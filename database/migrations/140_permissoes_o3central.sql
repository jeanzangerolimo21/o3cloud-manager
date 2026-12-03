INSERT INTO auth_perfil_permissoes (perfil_id, menu_key, permitido, nivel_acesso)
SELECT p.id, k.menu_key, 1, k.nivel
FROM auth_perfis p
JOIN (
    SELECT 'ADMIN' codigo, 'o3central_dashboard' menu_key, 'EDICAO' nivel UNION ALL
    SELECT 'ADMIN', 'o3central_gateways', 'EDICAO' UNION ALL
    SELECT 'ADMIN', 'o3central_servicos', 'EDICAO' UNION ALL
    SELECT 'ADMIN', 'o3central_terminais', 'EDICAO' UNION ALL
    SELECT 'ADMIN', 'o3central_instaladores', 'EDICAO' UNION ALL
    SELECT 'OPERACOES', 'o3central_dashboard', 'EDICAO' UNION ALL
    SELECT 'OPERACOES', 'o3central_gateways', 'EDICAO' UNION ALL
    SELECT 'OPERACOES', 'o3central_servicos', 'EDICAO' UNION ALL
    SELECT 'OPERACOES', 'o3central_terminais', 'EDICAO' UNION ALL
    SELECT 'OPERACOES', 'o3central_instaladores', 'EDICAO' UNION ALL
    SELECT 'DIRETORIA', 'o3central_dashboard', 'LEITURA' UNION ALL
    SELECT 'SUPORTE', 'o3central_dashboard', 'LEITURA' UNION ALL
    SELECT 'SUPORTE', 'o3central_terminais', 'LEITURA'
) k ON k.codigo = p.codigo
WHERE NOT EXISTS (
    SELECT 1 FROM auth_perfil_permissoes pp
    WHERE pp.perfil_id = p.id AND pp.menu_key = k.menu_key
);
