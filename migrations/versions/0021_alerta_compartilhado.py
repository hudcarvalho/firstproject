"""Alertas compartilhados com outros usuários

Revision ID: 0021_alerta_compartilhado
Revises: 0020_complemento_empresa
Create Date: 2026-12-04 10:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = '0021_alerta_compartilhado'
down_revision = '0020_complemento_empresa'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'alerta_compartilhamento',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('alerta_id', sa.Integer(), nullable=False),
        sa.Column('usuario_id', sa.Integer(), nullable=False),
        sa.Column('concluido_em', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['alerta_id'], ['alerta.id'], name='fk_alerta_compartilhamento_alerta_id_alerta'),
        sa.ForeignKeyConstraint(['usuario_id'], ['usuario.id'], name='fk_alerta_compartilhamento_usuario_id_usuario'),
        sa.PrimaryKeyConstraint('id', name='pk_alerta_compartilhamento'),
        sa.UniqueConstraint('alerta_id', 'usuario_id', name='uq_alerta_compartilhamento_alerta_id_usuario_id'),
    )
    with op.batch_alter_table('alerta_compartilhamento') as batch_op:
        batch_op.create_index('ix_alerta_compartilhamento_alerta_id', ['alerta_id'])
        batch_op.create_index('ix_alerta_compartilhamento_usuario_id', ['usuario_id'])


def downgrade():
    op.drop_table('alerta_compartilhamento')
