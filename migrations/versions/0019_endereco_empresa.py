"""Endereço no cadastro da empresa (endereço, número, bairro, cidade e CEP)

Revision ID: 0019_endereco_empresa
Revises: 0018_alerta_hora
Create Date: 2026-11-30 18:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = '0019_endereco_empresa'
down_revision = '0018_alerta_hora'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('empresa') as batch_op:
        batch_op.add_column(sa.Column('endereco', sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('numero', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('bairro', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('cidade', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('cep', sa.String(length=9), nullable=True))


def downgrade():
    with op.batch_alter_table('empresa') as batch_op:
        for coluna in ('cep', 'cidade', 'bairro', 'numero', 'endereco'):
            batch_op.drop_column(coluna)
