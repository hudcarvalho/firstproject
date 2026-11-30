"""Complemento do endereço e telefone com espaço para telefone e celular

Revision ID: 0020_complemento_empresa
Revises: 0019_endereco_empresa
Create Date: 2026-11-30 20:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = '0020_complemento_empresa'
down_revision = '0019_endereco_empresa'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('empresa') as batch_op:
        batch_op.add_column(sa.Column('complemento', sa.String(length=100), nullable=True))
        batch_op.alter_column('telefone', existing_type=sa.String(length=30), type_=sa.String(length=60),
                              existing_nullable=True)


def downgrade():
    with op.batch_alter_table('empresa') as batch_op:
        batch_op.alter_column('telefone', existing_type=sa.String(length=60), type_=sa.String(length=30),
                              existing_nullable=True)
        batch_op.drop_column('complemento')
