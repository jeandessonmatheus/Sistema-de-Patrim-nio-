from typing import List, Dict, Any


def os_urgentes(ordens) -> List:
    return [o for o in ordens if (o.prioridade or '').lower() == 'urgente']


def os_atrasadas(ordens) -> List:
    return [o for o in ordens if getattr(o, 'atrasada', False)]


def count_os_criticas(ordens) -> int:
    return sum(1 for o in ordens if (o.prioridade == 'urgente' or getattr(o, 'atrasada', False)))


def build_alertas_operacionais(
    os_urgentes_count: int,
    os_atrasadas_count: int,
    transferencias_sem_confirmacao_count: int,
    transferencia_horas: int,
    ordens_url: str,
    ordens_urgentes_url: str,
    transferencias_url: str
) -> List[Dict[str, Any]]:
    alertas = []
    if os_urgentes_count:
        alertas.append({
            'tipo': 'danger',
            'titulo': 'Ordens urgentes pendentes',
            'descricao': f'{os_urgentes_count} OS com prioridade urgente.',
            'url': ordens_urgentes_url
        })
    if os_atrasadas_count:
        alertas.append({
            'tipo': 'warning',
            'titulo': 'Ordens atrasadas de SLA',
            'descricao': f'{os_atrasadas_count} OS acima do prazo de SLA.',
            'url': ordens_url
        })
    if transferencias_sem_confirmacao_count:
        alertas.append({
            'tipo': 'info',
            'titulo': 'Transferências sem confirmação',
            'descricao': (
                f'{transferencias_sem_confirmacao_count} transferências aguardam confirmação '
                f'há mais de {transferencia_horas} horas.'
            ),
            'url': transferencias_url
        })
    return alertas

