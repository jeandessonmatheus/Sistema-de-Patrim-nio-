from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from datetime import datetime, UTC
import unicodedata

db = SQLAlchemy()


def utcnow():
    """Retorna UTC ingênuo para compatibilidade com colunas DateTime atuais."""
    return datetime.now(UTC).replace(tzinfo=None)

# Tabela de associação entre usuários e roles
user_roles = db.Table('user_roles',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id'), primary_key=True),
    db.Column('role_id', db.Integer, db.ForeignKey('role.id'), primary_key=True)
)

# Tabela de associação entre roles e permissions
role_permissions = db.Table('role_permissions',
    db.Column('role_id', db.Integer, db.ForeignKey('role.id'), primary_key=True),
    db.Column('permission_id', db.Integer, db.ForeignKey('permission.id'), primary_key=True)
)

# Tabela de associação direta entre usuários e permissões
user_permissions = db.Table('user_permissions',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id'), primary_key=True),
    db.Column('permission_id', db.Integer, db.ForeignKey('permission.id'), primary_key=True)
)

# Tabela de associação entre setores e responsáveis (múltiplos usuários por setor)
setor_responsaveis = db.Table('setor_responsaveis',
    db.Column('setor_id', db.Integer, db.ForeignKey('setor.id'), primary_key=True),
    db.Column('user_id', db.Integer, db.ForeignKey('user.id'), primary_key=True)
)

class Permission(db.Model):
    """Modelo de permissão."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(200))
    
    def __repr__(self):
        return f'<Permission {self.name}>'

class Role(db.Model):
    """Modelo de perfil de acesso."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(200))
    permissions = db.relationship('Permission', secondary=role_permissions, backref='roles')
    
    def has_permission(self, permission_name):
        """Verifica se o perfil tem uma permissão específica."""
        return any(p.name == permission_name for p in self.permissions)
    
    def __repr__(self):
        return f'<Role {self.name}>'

class User(UserMixin, db.Model):
    """Modelo de usuário para autenticação."""
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    ativo = db.Column(db.Boolean, default=True, nullable=False)
    desativado_em = db.Column(db.DateTime, nullable=True)
    motivo_desativacao = db.Column(db.String(255), nullable=True)
    excluido = db.Column(db.Boolean, default=False, nullable=False)
    excluido_em = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    roles = db.relationship('Role', secondary=user_roles, backref='users')
    direct_permissions = db.relationship('Permission', secondary=user_permissions, backref='users_with_direct_permission')
    
    def set_password(self, password):
        """Define a senha com hash seguro."""
        self.password_hash = generate_password_hash(password)
    
    def check_password(self, password):
        """Verifica se a senha está correta."""
        return check_password_hash(self.password_hash, password)
    
    def has_role(self, role_name):
        """Verifica se o usuário tem um perfil específico."""
        def _norm(value):
            raw = (value or '').strip().lower().replace('-', '_').replace(' ', '_')
            normalized = unicodedata.normalize('NFD', raw)
            normalized = ''.join(ch for ch in normalized if unicodedata.category(ch) != 'Mn')
            while '__' in normalized:
                normalized = normalized.replace('__', '_')
            return normalized.strip('_')

        target = _norm(role_name)
        aliases = {
            'super_admin': {'super_admin', 'superadministrador', 'super_administrador'},
            'admin': {'admin', 'administrador'},
            'usuario': {'usuario', 'user'}
        }
        valid = aliases.get(target, {target})
        return any(_norm(r.name) in valid for r in self.roles)
    
    def has_permission(self, permission_name):
        """Verifica se o usuário tem uma permissão específica (via roles ou direta)."""
        if self.has_role('super_admin'):
            return True
        # Primeiro verifica permissões diretas
        if self.has_direct_permission(permission_name):
            return True
        # Depois verifica permissões via roles
        for role in self.roles:
            if role.has_permission(permission_name):
                return True
        return False
    
    def has_direct_permission(self, permission_name):
        """Verifica se o usuário tem uma permissão direta."""
        return any(p.name == permission_name for p in self.direct_permissions)
    
    def add_permission(self, permission_name):
        """Adiciona uma permissão direta ao usuário."""
        permission = Permission.query.filter_by(name=permission_name).first()
        if permission and permission not in self.direct_permissions:
            self.direct_permissions.append(permission)
            return True
        return False
    
    def remove_permission(self, permission_name):
        """Remove uma permissão direta do usuário."""
        permission = Permission.query.filter_by(name=permission_name).first()
        if permission and permission in self.direct_permissions:
            self.direct_permissions.remove(permission)
            return True
        return False
    
    def get_permissions(self):
        """Retorna todas as permissões do usuário (via roles)."""
        permissions = set()
        for role in self.roles:
            for permission in role.permissions:
                permissions.add(permission.name)
        return list(permissions)
    
    def get_all_permissions(self):
        """Retorna todas as permissões do usuário (roles + diretas)."""
        permissions = set()
        # Permissões via roles
        for role in self.roles:
            for permission in role.permissions:
                permissions.add(permission.name)
        # Permissões diretas
        for permission in self.direct_permissions:
            permissions.add(permission.name)
        return list(permissions)
    
    def __repr__(self):
        return f'<User {self.username}>'

    @property
    def is_active(self):
        """Usuário desativado não deve autenticar."""
        return bool(self.ativo)


class ApiRefreshToken(db.Model):
    """Refresh token persistido para rotação e revogação na API."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    token_hash = db.Column(db.String(128), unique=True, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    revoked = db.Column(db.Boolean, default=False, nullable=False)
    revoked_at = db.Column(db.DateTime, nullable=True)
    ip = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)

    user = db.relationship('User', backref='api_refresh_tokens')

    def __repr__(self):
        return f'<ApiRefreshToken user={self.user_id} revoked={self.revoked}>'


class LoginAttemptState(db.Model):
    """Controle persistente de tentativas de login por IP+usuário."""
    id = db.Column(db.Integer, primary_key=True)
    attempt_key = db.Column(db.String(180), unique=True, nullable=False, index=True)
    count = db.Column(db.Integer, default=0, nullable=False)
    first_attempt_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    blocked_until = db.Column(db.DateTime, nullable=True)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    def __repr__(self):
        return f'<LoginAttemptState key={self.attempt_key} count={self.count}>'


class RateLimitBucket(db.Model):
    """Bucket persistente de rate limit por escopo+chave."""
    id = db.Column(db.Integer, primary_key=True)
    scope = db.Column(db.String(80), nullable=False, index=True)
    bucket_key = db.Column(db.String(180), nullable=False, index=True)
    window_start = db.Column(db.DateTime, default=utcnow, nullable=False)
    count = db.Column(db.Integer, default=0, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('scope', 'bucket_key', name='uq_rate_limit_scope_bucket'),
    )

    def __repr__(self):
        return f'<RateLimitBucket scope={self.scope} key={self.bucket_key} count={self.count}>'


class Setor(db.Model):
    """Modelo de setor/departamento."""
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), unique=True, nullable=False)
    descricao = db.Column(db.Text)
    responsavel_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    responsavel = db.relationship('User', backref='setores_responsavel')
    responsaveis = db.relationship('User', secondary=setor_responsaveis, backref='setores_como_responsavel')

    @property
    def responsavel_ids(self):
        ids = [u.id for u in self.responsaveis]
        if self.responsavel_id and self.responsavel_id not in ids:
            ids.append(self.responsavel_id)
        return ids

    @property
    def responsaveis_nomes(self):
        nomes = [u.username for u in self.responsaveis]
        if self.responsavel and self.responsavel.username not in nomes:
            nomes.append(self.responsavel.username)
        return nomes
    
    def __repr__(self):
        return f'<Setor {self.nome}>'

class Log(db.Model):
    """Modelo de log para auditoria global."""
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    acao = db.Column(db.String(50), nullable=False)  # criar, editar, excluir
    tabela = db.Column(db.String(50), nullable=False)
    registro_id = db.Column(db.Integer, nullable=False)
    dados_anteriores = db.Column(db.Text)  # JSON string
    dados_novos = db.Column(db.Text)  # JSON string
    ip = db.Column(db.String(45), nullable=True)  # IPv4 or IPv6
    data_hora = db.Column(db.DateTime, default=utcnow)
    
    usuario = db.relationship('User', backref='logs')
    
    def __repr__(self):
        return f'<Log {self.acao} - {self.tabela} - {self.registro_id}>'


class Categoria(db.Model):
    """Modelo de categoria de ativo."""
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), unique=True, nullable=False)
    descricao = db.Column(db.Text)
    ativa = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    
    def __repr__(self):
        return f'<Categoria {self.nome}>'


class Ativo(db.Model):
    """Modelo de ativo/patrimônio."""
    id = db.Column(db.Integer, primary_key=True)
    numero_patrimonio = db.Column(db.String(50), unique=True, nullable=False)
    nome = db.Column(db.String(200), nullable=False)
    marca = db.Column(db.String(100))
    modelo = db.Column(db.String(100))
    status = db.Column(db.String(50), default='ativo')  # ativo, em_reparo, pendente_transferencia, baixado, transferido
    observacoes = db.Column(db.Text)
    fornecedor = db.Column(db.String(200), nullable=True)
    nota_fiscal = db.Column(db.String(100), nullable=True)
    valor_compra = db.Column(db.Numeric(12, 2), nullable=True)
    data_compra = db.Column(db.Date, nullable=True)
    garantia_ate = db.Column(db.Date, nullable=True)
    vida_util_meses = db.Column(db.Integer, nullable=True)
    
    # Foreign Keys
    categoria_id = db.Column(db.Integer, db.ForeignKey('categoria.id'))
    setor_id = db.Column(db.Integer, db.ForeignKey('setor.id'))
    
    # Soft delete
    excluido = db.Column(db.Boolean, default=False)
    data_exclusao = db.Column(db.DateTime)
    
    # Timestamps
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    
    # Relationships
    categoria = db.relationship('Categoria', backref='ativos')
    setor = db.relationship('Setor', backref='ativos')
    imagens = db.relationship('AtivoImagem', backref='ativo', cascade='all, delete-orphan', order_by='AtivoImagem.ordem')
    historico = db.relationship('AtivoHistorico', backref='ativo', cascade='all, delete-orphan', order_by='AtivoHistorico.timestamp.desc()')
    
    def __repr__(self):
        return f'<Ativo {self.numero_patrimonio} - {self.nome}>'

    @property
    def idade_meses(self):
        if not self.data_compra:
            return 0
        hoje = utcnow().date()
        meses = (hoje.year - self.data_compra.year) * 12 + (hoje.month - self.data_compra.month)
        if hoje.day < self.data_compra.day:
            meses -= 1
        return max(0, meses)

    @property
    def depreciacao_percentual(self):
        if not self.vida_util_meses or self.vida_util_meses <= 0:
            return 0
        return min(100, round((self.idade_meses / self.vida_util_meses) * 100, 2))

    @property
    def valor_atual_estimado(self):
        if self.valor_compra is None:
            return None
        percentual_restante = max(0, 100 - self.depreciacao_percentual) / 100
        return round(float(self.valor_compra) * percentual_restante, 2)

    @property
    def garantia_status(self):
        if not self.garantia_ate:
            return 'nao_informada'
        return 'vigente' if self.garantia_ate >= utcnow().date() else 'vencida'


class AtivoImagem(db.Model):
    """Modelo de imagem de ativo."""
    id = db.Column(db.Integer, primary_key=True)
    ativo_id = db.Column(db.Integer, db.ForeignKey('ativo.id'), nullable=False)
    imagem_path = db.Column(db.String(255), nullable=False)
    ordem = db.Column(db.Integer, default=0)  # 1, 2, 3, 4
    created_at = db.Column(db.DateTime, default=utcnow)
    
    def __repr__(self):
        return f'<AtivoImagem {self.ativo_id} - {self.ordem}>'


class AtivoHistorico(db.Model):
    """Modelo de histórico automático de ativo."""
    id = db.Column(db.Integer, primary_key=True)
    ativo_id = db.Column(db.Integer, db.ForeignKey('ativo.id'), nullable=False)
    acao = db.Column(db.String(50), nullable=False)  # criar, editar, excluir, transferir_setor
    usuario_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    dados_anteriores = db.Column(db.Text)  # JSON string
    dados_novos = db.Column(db.Text)  # JSON string
    timestamp = db.Column(db.DateTime, default=utcnow)
    
    usuario = db.relationship('User', backref='historico_ativos')
    
    def __repr__(self):
        return f'<AtivoHistorico {self.ativo_id} - {self.acao}>'


class AtivoTransferencia(db.Model):
    """Registro formal de transferência de ativo com assinaturas."""
    id = db.Column(db.Integer, primary_key=True)
    ativo_id = db.Column(db.Integer, db.ForeignKey('ativo.id'), nullable=False)
    setor_origem_id = db.Column(db.Integer, db.ForeignKey('setor.id'), nullable=True)
    setor_destino_id = db.Column(db.Integer, db.ForeignKey('setor.id'), nullable=False)
    assinatura_origem = db.Column(db.String(200), nullable=False)
    assinatura_destino = db.Column(db.String(200), nullable=True)
    motivo = db.Column(db.Text, nullable=True)
    foto_origem_path = db.Column(db.String(255), nullable=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    status = db.Column(db.String(30), default='solicitada', nullable=False)
    aprovado_por_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    aprovado_em = db.Column(db.DateTime, nullable=True)
    rejeicao_motivo = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    ativo = db.relationship('Ativo', backref='transferencias')
    setor_origem = db.relationship('Setor', foreign_keys=[setor_origem_id])
    setor_destino = db.relationship('Setor', foreign_keys=[setor_destino_id])
    usuario = db.relationship('User', foreign_keys=[usuario_id])
    aprovado_por = db.relationship('User', foreign_keys=[aprovado_por_id])

    def __repr__(self):
        return f'<AtivoTransferencia ativo={self.ativo_id} destino={self.setor_destino_id}>'


class AtivoInventario(db.Model):
    """Conferência de inventário feita no campo, inclusive pelo app offline."""
    id = db.Column(db.Integer, primary_key=True)
    ativo_id = db.Column(db.Integer, db.ForeignKey('ativo.id'), nullable=True)
    numero_patrimonio = db.Column(db.String(50), nullable=False, index=True)
    status_conferencia = db.Column(db.String(30), default='encontrado', nullable=False)
    observacao = db.Column(db.Text, nullable=True)
    origem = db.Column(db.String(30), default='web', nullable=False)
    usuario_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    ativo = db.relationship('Ativo', backref='inventarios')
    usuario = db.relationship('User')


class OrdemServico(db.Model):
    """Modelo de Ordem de Serviço."""
    id = db.Column(db.Integer, primary_key=True)
    numero_os = db.Column(db.String(20), unique=True, nullable=False)
    
    # Ativo relacionado
    ativo_id = db.Column(db.Integer, db.ForeignKey('ativo.id'), nullable=False)
    
    # Descrição do problema
    descricao_problema = db.Column(db.Text, nullable=False)
    
    # Prioridade: baixa, media, alta, urgente
    prioridade = db.Column(db.String(20), default='media')
    
    # Status: aberta, em_andamento, aguardando_peca, finalizada, cancelada
    status = db.Column(db.String(20), default='aberta')
    
    # Técnico responsável
    tecnico_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    
    # Fotos
    foto_antes = db.Column(db.String(255), nullable=False)
    foto_depois = db.Column(db.String(255), nullable=True)
    
    # Datas
    data_abertura = db.Column(db.DateTime, default=utcnow)
    data_fechamento = db.Column(db.DateTime, nullable=True)
    
    # Usuários
    usuario_abertura_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    usuario_fechamento_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    
    # Timestamps
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    
    # Relationships
    ativo = db.relationship('Ativo', backref='ordens_servico')
    tecnico = db.relationship('User', foreign_keys=[tecnico_id], backref='os_como_tecnico')
    usuario_abertura = db.relationship('User', foreign_keys=[usuario_abertura_id], backref='os_abertas')
    usuario_fechamento = db.relationship('User', foreign_keys=[usuario_fechamento_id], backref='os_fechadas')
    
    def __repr__(self):
        return f'<OrdemServico {self.numero_os}>'

    @property
    def sla_horas(self):
        mapa = {
            'baixa': 72,
            'media': 48,
            'alta': 24,
            'urgente': 8
        }
        return mapa.get((self.prioridade or '').lower(), 48)

    @property
    def prazo_sla(self):
        from datetime import timedelta
        return self.data_abertura + timedelta(hours=self.sla_horas)

    @property
    def atrasada(self):
        if self.status in ['finalizada', 'cancelada']:
            return False
        return utcnow() > self.prazo_sla
    
    @staticmethod
    def gerar_numero_os():
        """Gera o próximo número de OS."""
        from sqlalchemy import func
        ultimo = db.session.query(func.max(OrdemServico.id)).scalar()
        novo_id = (ultimo or 0) + 1
        return f'OS-{novo_id:04d}'


class OrdemServicoChecklist(db.Model):
    """Checklist técnico vinculado à OS."""
    id = db.Column(db.Integer, primary_key=True)
    os_id = db.Column(db.Integer, db.ForeignKey('ordem_servico.id'), nullable=False)
    item = db.Column(db.String(200), nullable=False)
    concluido = db.Column(db.Boolean, default=False)
    observacao = db.Column(db.Text, nullable=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    ordem_servico = db.relationship('OrdemServico', backref='checklist_itens')
    usuario = db.relationship('User')


class OrdemServicoAnexo(db.Model):
    """Anexos extras de execução da OS (além das fotos antes/depois)."""
    id = db.Column(db.Integer, primary_key=True)
    os_id = db.Column(db.Integer, db.ForeignKey('ordem_servico.id'), nullable=False)
    arquivo_path = db.Column(db.String(255), nullable=False)
    nome_original = db.Column(db.String(255), nullable=False)
    usuario_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    ordem_servico = db.relationship('OrdemServico', backref='anexos')
    usuario = db.relationship('User')


class OrdemServicoLaudo(db.Model):
    """Laudo técnico final da OS."""
    id = db.Column(db.Integer, primary_key=True)
    os_id = db.Column(db.Integer, db.ForeignKey('ordem_servico.id'), unique=True, nullable=False)
    conteudo = db.Column(db.Text, nullable=False)
    usuario_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    ordem_servico = db.relationship('OrdemServico', backref='laudo')
    usuario = db.relationship('User')

