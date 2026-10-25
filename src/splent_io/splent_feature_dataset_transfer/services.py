from splent_io.splent_feature_dataset_transfer.repositories import DatasetTransferRepository
from splent_framework.services.BaseService import BaseService


class DatasetTransferService(BaseService):
    def __init__(self):
        super().__init__(DatasetTransferRepository())
