# Provide compatability with old referia versions by providing referia.data.Data()

from .assess.data import CustomDataFrame
from .config.interface import Interface
from .util import dates

def Data(user_file="_referia.yml", directory=".", run_date=None):
    """
    Return a CustomDataFrame object.

    :param user_file: The name of the user file with interface settings to be loaded in.
    :type user_file: str
    :param directory: The directory to look for the user file in.
    :type directory: str
    :param run_date: The date to give the flow, a ``datetime.date`` (CIP-0046). By
        default, today's date in UTC. A flow that sets its own keeps it.
    :type run_date: datetime.date
    :return: The CustomDataFrame object.
    """

    # Trusted local/Jupyter helper (not HTTP). Opt out of CIP-000A path jail.
    interface = Interface.from_file(
        user_file=user_file, directory=directory, unbounded_paths=True
    )
    data = CustomDataFrame.from_flow(interface, run_date=run_date or dates.utc_today())
    return data
