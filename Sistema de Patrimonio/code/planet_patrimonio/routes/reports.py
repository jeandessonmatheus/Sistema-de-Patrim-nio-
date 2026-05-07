from flask_login import current_user, login_required
from sqlalchemy import or_

from decorators import permission_required
from models import Ativo, AtivoTransferencia, OrdemServico, Setor, User


def register_report_routes(app, *, apply_ativo_scope, apply_os_scope, is_global_asset_viewer,
                           format_money, date_br, datetime_br, pdf_table_report):
    @app.route('/relatorios/ativos.pdf')
    @login_required
    @permission_required('acessar_ativos')
    def relatorio_ativos_pdf():
        ativos_rel = apply_ativo_scope(Ativo.query.filter(Ativo.excluido == False)).order_by(Ativo.numero_patrimonio).all()
        rows = [[
            a.numero_patrimonio,
            a.nome,
            a.categoria.nome if a.categoria else '-',
            a.setor.nome if a.setor else '-',
            a.status,
            a.fornecedor or '-',
            a.nota_fiscal or '-',
            format_money(a.valor_compra),
            format_money(a.valor_atual_estimado),
            f'{a.depreciacao_percentual}%'
        ] for a in ativos_rel]
        return pdf_table_report(
            'Relatório de Ativos',
            ['Patrimônio', 'Nome', 'Categoria', 'Setor', 'Status', 'Fornecedor', 'NF', 'Compra', 'Valor atual', 'Deprec.'],
            rows,
            'relatorio_ativos.pdf'
        )

    @app.route('/relatorios/inventario.pdf')
    @login_required
    @permission_required('acessar_ativos')
    def relatorio_inventario_pdf():
        ativos_rel = apply_ativo_scope(Ativo.query.filter(Ativo.excluido == False)).order_by(Ativo.setor_id, Ativo.numero_patrimonio).all()
        rows = [[
            a.setor.nome if a.setor else 'Sem setor',
            a.numero_patrimonio,
            a.nome,
            a.status,
            date_br(a.data_compra),
            date_br(a.garantia_ate),
            str(a.vida_util_meses or '-'),
            f'{a.depreciacao_percentual}%'
        ] for a in ativos_rel]
        return pdf_table_report(
            'Inventário Patrimonial',
            ['Setor', 'Patrimônio', 'Nome', 'Status', 'Compra', 'Garantia até', 'Vida útil meses', 'Deprec.'],
            rows,
            'inventario_patrimonial.pdf'
        )

    @app.route('/relatorios/ordens-servico.pdf')
    @login_required
    @permission_required('acessar_ordens_servico')
    def relatorio_ordens_pdf():
        ordens_rel = apply_os_scope(OrdemServico.query).order_by(OrdemServico.data_abertura.desc()).limit(1000).all()
        rows = [[
            o.numero_os,
            o.ativo.numero_patrimonio if o.ativo else '-',
            o.ativo.nome if o.ativo else '-',
            o.prioridade,
            o.status,
            o.tecnico.username if o.tecnico else '-',
            datetime_br(o.data_abertura),
            datetime_br(o.data_fechamento),
            'Sim' if o.atrasada else 'Não'
        ] for o in ordens_rel]
        return pdf_table_report(
            'Relatório de Ordens de Serviço',
            ['OS', 'Patrimônio', 'Ativo', 'Prioridade', 'Status', 'Técnico', 'Abertura', 'Fechamento', 'Atrasada'],
            rows,
            'relatorio_ordens_servico.pdf'
        )

    @app.route('/relatorios/transferencias.pdf')
    @login_required
    @permission_required('acessar_transferencias')
    def relatorio_transferencias_pdf():
        query = AtivoTransferencia.query
        if not is_global_asset_viewer():
            query = query.join(Setor, AtivoTransferencia.setor_destino_id == Setor.id).filter(
                or_(Setor.responsavel_id == current_user.id, Setor.responsaveis.any(User.id == current_user.id))
            )
        transferencias_rel = query.order_by(AtivoTransferencia.created_at.desc()).limit(1000).all()
        rows = [[
            t.ativo.numero_patrimonio if t.ativo else '-',
            t.ativo.nome if t.ativo else '-',
            t.setor_origem.nome if t.setor_origem else '-',
            t.setor_destino.nome if t.setor_destino else '-',
            t.status,
            t.usuario.username if t.usuario else '-',
            datetime_br(t.created_at),
            datetime_br(t.aprovado_em)
        ] for t in transferencias_rel]
        return pdf_table_report(
            'Relatório de Transferências',
            ['Patrimônio', 'Ativo', 'Origem', 'Destino', 'Status', 'Solicitante', 'Solicitada em', 'Decidida em'],
            rows,
            'relatorio_transferencias.pdf'
        )
