from datetime import datetime, timedelta, UTC
from sqlalchemy import func

from models import db, Ativo, OrdemServico


def utcnow():
    """Retorna UTC ingênuo para compatibilidade com colunas DateTime atuais."""
    return datetime.now(UTC).replace(tzinfo=None)


class PatrimonioService:
    """Camada de regras de negócio para ativos e indicadores."""

    @staticmethod
    def gerar_numero_patrimonio():
        ultimo = db.session.query(func.max(Ativo.id)).scalar() or 0
        return f'PAT-{(ultimo + 1):06d}'

    @staticmethod
    def ativos_sem_inventario_count(dias=90):
        limite = utcnow() - timedelta(days=dias)
        return Ativo.query.filter(
            Ativo.excluido == False,
            Ativo.updated_at < limite
        ).count()

    @staticmethod
    def mttr_horas():
        finalizadas = OrdemServico.query.filter(
            OrdemServico.status == 'finalizada',
            OrdemServico.data_fechamento.isnot(None)
        ).all()
        if not finalizadas:
            return 0
        total_segundos = sum((os_item.data_fechamento - os_item.data_abertura).total_seconds() for os_item in finalizadas)
        return round(total_segundos / len(finalizadas) / 3600, 2)

