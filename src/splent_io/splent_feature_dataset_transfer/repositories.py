from splent_io.splent_feature_dataset_transfer.models import DatasetTransfer
from splent_framework.repositories.BaseRepository import BaseRepository


class DatasetTransferRepository(BaseRepository):
    def __init__(self):
        super().__init__(DatasetTransfer)
